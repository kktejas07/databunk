import asyncio
import hashlib
import ipaddress
import math
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, field_validator
from pymongo import UpdateOne

from .. import analysis, audit, policy, report
from ..config import settings
from ..db import get_db
from ..security import can_operate, current_user, new_id, now, public
from .devices import get_device

router = APIRouter(tags=["jobs"])
CLOUDS = ("google_drive", "google_photos", "onedrive", "dropbox", "s3", "sftp", "webdav")
SPACE_MARGIN = 1.10


class JobIn(BaseModel):
    source_type: Literal["device", "cloud", "local"] = "device"
    source_device_id: str | None = None
    source_cloud_provider: Literal[CLOUDS] | None = None
    target_type: Literal["device", "cloud"]
    target_device_id: str | None = None
    cloud_provider: Literal[CLOUDS] | None = None
    target_connection_id: str | None = Field(None, max_length=64)     # kept so that the plan can be opened again later
    transport: Literal["usb", "wifi_direct", "lan", "cloud"]
    chunk_size: int = Field(settings.default_chunk_size, ge=settings.min_chunk_size, le=settings.max_chunk_size)


class FileIn(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mime: str | None = Field(None, max_length=120)
    modified_at: datetime | None = None
    accessed_at: datetime | None = None
    phash: str | None = Field(None, max_length=64)
    device_label: policy.Classification | None = None

    @field_validator("modified_at", "accessed_at")
    @classmethod
    def _utc(cls, v):
        if v is None:
            return v
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)


class ManifestIn(BaseModel):
    files: list[FileIn] = Field(max_length=5000)
    final: bool = False


class ChunkIn(BaseModel):
    index: int = Field(ge=0)


class CompleteIn(BaseModel):
    target_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FailIn(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class ConfirmIn(BaseModel):
    confirm: bool


async def get_job(db, user: dict, job_id: str) -> dict:
    job = await db.jobs.find_one({"_id": job_id, "org_id": user["org_id"]})
    if not job:
        raise HTTPException(404, "Job not found")
    return job


def _need(job: dict, *statuses: str):
    if job["status"] not in statuses:
        raise HTTPException(409, f"Job is '{job['status']}'; this needs: {', '.join(statuses)}")


async def _get_file(db, job: dict, file_id: str) -> dict:
    f = await db.files.find_one({"_id": file_id, "job_id": job["_id"]})
    if not f:
        raise HTTPException(404, "File not found in this job")
    if f.get("decision") != "transfer":
        raise HTTPException(409, f"File is not approved for transfer (decision: {f.get('decision')})")
    return f


def _file_id(job_id: str, path: str) -> str:
    return hashlib.sha1(f"{job_id}:{path}".encode()).hexdigest()


async def _preflight(db, job: dict, transfer_bytes: int) -> list[dict]:
    """Checks the backend can make. Battery, heat and cloud quota are checked on the device."""
    issues = []
    if job["target_type"] == "device":
        target = await db.devices.find_one({"_id": job["target_device_id"]})
        needed = int(transfer_bytes * SPACE_MARGIN)
        if target and target.get("storage_total") and target["storage_free"] < needed:
            issues.append({"code": "insufficient_space", "blocking": True,
                           "message": f"Target has {report.human(target['storage_free'])} free; "
                                      f"the plan needs {report.human(needed)} including a 10% margin."})
    return issues


async def _transfer_bytes(db, job_id: str) -> int:
    total = 0
    async for f in db.files.find({"job_id": job_id, "decision": "transfer"}, {"size": 1}):
        total += f["size"]
    return total


@router.post("/jobs", status_code=201)
async def create_job(body: JobIn, user: dict = Depends(can_operate)):
    db = get_db()
    if body.source_type == "local":
        if body.target_type != "cloud":
            raise HTTPException(400, "Files from this device can only go to a cloud or server")
    elif body.source_type == "device":
        if not body.source_device_id:
            raise HTTPException(400, "source_device_id is required for a device source")
        await get_device(db, user["org_id"], body.source_device_id)
    else:
        if not body.source_cloud_provider:
            raise HTTPException(400, "source_cloud_provider is required for a cloud source")
        if body.target_type != "cloud":
            raise HTTPException(400, "A cloud source can only move to a cloud target")
    if body.target_type == "device":
        if not body.target_device_id:
            raise HTTPException(400, "target_device_id is required for a device target")
        await get_device(db, user["org_id"], body.target_device_id)
        pair = {body.source_device_id, body.target_device_id}
        paired = False
        async for p in db.pairings.find({"org_id": user["org_id"], "status": "claimed"}):
            if {p["source_device_id"], p["target_device_id"]} == pair:
                paired = True
                break
        if not paired:
            raise HTTPException(409, "Pair the two devices before creating a job")
    elif not body.cloud_provider:
        raise HTTPException(400, "cloud_provider is required for a cloud target")
    if body.target_connection_id and not await db.cloud_connections.find_one(
            {"_id": body.target_connection_id, "org_id": user["org_id"], "provider": body.cloud_provider}):
        raise HTTPException(404, "Connection not found")

    job = {"_id": new_id(), "org_id": user["org_id"], "created_by": user["_id"], "status": "created",
           "created_at": now().isoformat(), "totals": {}, "preflight": [], **body.model_dump()}
    await db.jobs.insert_one(job)
    await audit.record(db, user["org_id"], user["_id"], "job_created", job["_id"],
                       {"transport": body.transport, "target_type": body.target_type})
    return public(job)


@router.get("/jobs")
async def list_jobs(user: dict = Depends(current_user)):
    db = get_db()
    cursor = db.jobs.find({"org_id": user["org_id"]}).sort("created_at", -1).limit(200)
    return [public(j) async for j in cursor]


@router.get("/jobs/{job_id}")
async def read_job(job_id: str, user: dict = Depends(current_user)):
    return public(await get_job(get_db(), user, job_id))


@router.post("/jobs/{job_id}/manifest")
async def upload_manifest(job_id: str, body: ManifestIn, user: dict = Depends(can_operate)):
    """Upload file metadata in batches of up to 5,000. Re-sending a path updates it."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "created", "scanning")
    ops = []
    for f in body.files:
        data = f.model_dump()
        for key in ("modified_at", "accessed_at"):
            data[key] = data[key].isoformat() if data[key] else None
        ops.append(UpdateOne(
            {"_id": _file_id(job_id, f.path)},
            {"$set": data,
             "$setOnInsert": {"job_id": job_id, "org_id": job["org_id"], "state": "pending",
                              "acked": [], "attempts": 0, "decision": None}},
            upsert=True))
    if ops:
        await db.files.bulk_write(ops, ordered=False)
    status = "scanned" if body.final else "scanning"
    await db.jobs.update_one({"_id": job_id}, {"$set": {"status": status}})
    count = await db.files.count_documents({"job_id": job_id})
    if body.final:
        await audit.record(db, job["org_id"], user["_id"], "manifest_uploaded", job_id, {"files": count})
    return {"status": status, "files": count}


class AnalyzeIn(BaseModel):
    # Admin choice: also skip files not opened or edited for this many days. Policy blocks and approvals still win.
    skip_idle_days: int | None = Field(None, ge=30, le=3650)


def _last_used(f: dict):
    times = [datetime.fromisoformat(f[k]) for k in ("modified_at", "accessed_at") if f.get(k)]
    return max(times) if times else None


@router.post("/jobs/{job_id}/analyze")
async def analyze_job(job_id: str, body: AnalyzeIn | None = None, user: dict = Depends(can_operate)):
    """Run duplicate, stale, large, junk and sensitivity checks, then apply policy."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "scanned", "planned")
    fields = {"path": 1, "size": 1, "sha256": 1, "modified_at": 1, "accessed_at": 1, "phash": 1, "device_label": 1}
    files = [f async for f in db.files.find({"job_id": job_id}, fields)]
    analysis.analyze(files, now(), settings.stale_days, settings.large_bytes)
    rules = await policy.load_rules(db, job["org_id"])

    idle_cutoff = now() - timedelta(days=body.skip_idle_days) if body and body.skip_idle_days else None
    idle_skipped = 0
    totals: dict[str, dict] = {}
    by_rule: dict[str, int] = {}
    ops = []
    for f in files:
        facts = {"ext": analysis.extension(f["path"]), "size": f["size"], "path": f["path"],
                 "classification": f["classification"], "is_duplicate": bool(f["flags"]["duplicate_of"]),
                 "is_junk": f["flags"]["junk"], "transport": job["transport"], "target_type": job["target_type"]}
        action, rule_name = policy.evaluate(rules, facts)
        decision = policy.DECISION[action]
        if idle_cutoff and decision == "transfer":
            used = _last_used(f)
            if used and used < idle_cutoff:
                decision, rule_name, action = "skip", report.IDLE_RULE, "skip"
                idle_skipped += 1
        chunks = math.ceil(f["size"] / job["chunk_size"])
        ops.append(UpdateOne({"_id": f["_id"]}, {"$set": {
            "classification": f["classification"], "flags": f["flags"], "decision": decision,
            "rule": rule_name, "encrypt_required": action == "require_encryption",
            "chunk_count": chunks, "state": "pending", "acked": [], "attempts": 0}}))
        bucket = totals.setdefault(decision, {"files": 0, "bytes": 0})
        bucket["files"] += 1
        bucket["bytes"] += f["size"]
        by_rule[rule_name] = by_rule.get(rule_name, 0) + 1
    if ops:
        await db.files.bulk_write(ops, ordered=False)

    summary = {
        "scanned": {"files": len(files), "bytes": sum(f["size"] for f in files)},
        **totals,
        "duplicates": sum(1 for f in files if f["flags"]["duplicate_of"]),
        "near_duplicates": sum(1 for f in files if f["flags"]["near_duplicate"]),
        "stale": sum(1 for f in files if f["flags"]["stale"]),
        "large": sum(1 for f in files if f["flags"]["large"]),
        "junk": sum(1 for f in files if f["flags"]["junk"]),
        "idle_skipped": idle_skipped,
    }
    preflight = await _preflight(db, job, totals.get("transfer", {}).get("bytes", 0))
    await db.jobs.update_one({"_id": job_id}, {"$set": {"status": "planned", "totals": summary, "preflight": preflight}})
    await audit.record(db, job["org_id"], user["_id"], "analysis_completed", job_id, summary)
    await audit.record(db, job["org_id"], user["_id"], "policy_evaluated", job_id, {"files_by_rule": by_rule})
    return {"status": "planned", "summary": summary, "preflight": preflight}


@router.get("/jobs/{job_id}/plan")
async def read_plan(
    job_id: str,
    decision: Literal["transfer", "skip", "block", "pending_approval"] | None = None,
    flag: Literal["duplicate", "near_duplicate", "stale", "large", "junk"] | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    user: dict = Depends(current_user),
):
    db = get_db()
    await get_job(db, user, job_id)
    query: dict = {"job_id": job_id}
    if decision:
        query["decision"] = decision
    if flag == "duplicate":
        query["flags.duplicate_of"] = {"$ne": None}
    elif flag:
        query[f"flags.{flag}"] = True
    total = await db.files.count_documents(query)
    cursor = db.files.find(query, {"acked": 0}).sort("path", 1).skip(skip).limit(limit)
    return {"total": total, "files": [public(f) async for f in cursor]}


@router.get("/jobs/{job_id}/left-behind")
async def left_behind(job_id: str, skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), user: dict = Depends(current_user)):
    """The files this plan does not copy, by name, with the reason in plain words."""
    db = get_db()
    await get_job(db, user, job_id)
    query = {"job_id": job_id, "decision": {"$in": ["skip", "block"]}}
    cursor = db.files.find(query, {"acked": 0}).sort("path", 1).skip(skip).limit(limit)
    return {"total": await db.files.count_documents(query),
            "files": [{"path": f["path"], "size": f["size"], "reason": report.why_left(f)} async for f in cursor]}


@router.post("/jobs/{job_id}/approve")
async def approve_plan(job_id: str, user: dict = Depends(can_operate)):
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "planned")
    pending = await db.files.count_documents({"job_id": job_id, "decision": "pending_approval"})
    if pending and user["role"] not in ("owner", "admin"):
        raise HTTPException(403, f"{pending} files need admin approval before this plan can go ahead")
    if pending:
        await db.files.update_many({"job_id": job_id, "decision": "pending_approval"},
                                   {"$set": {"decision": "transfer", "approved_by": user["_id"]}})
    await db.jobs.update_one({"_id": job_id}, {"$set": {"status": "approved", "approved_by": user["_id"]}})
    await audit.record(db, job["org_id"], user["_id"], "plan_approved", job_id, {"files_needing_approval": pending})
    return {"status": "approved", "approved_sensitive_files": pending}


@router.post("/jobs/{job_id}/start")
async def start_transfer(job_id: str, user: dict = Depends(can_operate)):
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "approved")
    preflight = await _preflight(db, job, await _transfer_bytes(db, job_id))
    if any(i["blocking"] for i in preflight):
        await db.jobs.update_one({"_id": job_id}, {"$set": {"preflight": preflight}})
        raise HTTPException(409, preflight[0]["message"])
    await db.jobs.update_one({"_id": job_id}, {"$set": {"status": "transferring", "started_at": now().isoformat(), "preflight": []}})
    await audit.record(db, job["org_id"], user["_id"], "transfer_started", job_id)
    return {"status": "transferring"}


class ReceiverIn(BaseModel):
    host: str = Field(max_length=45)


@router.post("/jobs/{job_id}/receiver")
async def receiver_ready(job_id: str, body: ReceiverIn, user: dict = Depends(can_operate)):
    """The receiving device says which address it is listening on, so the sending device can find it.
    Only a private network address is accepted. File content is still sealed with the pairing key."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "approved", "transferring")
    if job.get("target_type") != "device":
        raise HTTPException(409, "Only a move to another device has a receiver")
    try:
        ip = ipaddress.ip_address(body.host)
    except ValueError:
        raise HTTPException(400, "That is not an IP address") from None
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        raise HTTPException(400, "The address must be on a private local network")
    await db.jobs.update_one({"_id": job_id}, {"$set": {"receiver_host": str(ip)}})
    await audit.record(db, job["org_id"], user["_id"], "receiver_ready", job_id)
    return {"receiver_host": str(ip)}


@router.post("/jobs/{job_id}/files/{file_id}/chunks")
async def ack_chunk(job_id: str, file_id: str, body: ChunkIn, user: dict = Depends(can_operate)):
    """Record that the target received and checked one chunk. Safe to repeat."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    f = await _get_file(db, job, file_id)
    if f["state"] != "pending":
        raise HTTPException(409, f"File is already {f['state']}")
    if body.index >= f["chunk_count"]:
        raise HTTPException(400, f"Chunk index out of range; file has {f['chunk_count']} chunks")
    await db.files.update_one({"_id": file_id}, {"$addToSet": {"acked": body.index}})
    acked = len(set(f["acked"]) | {body.index})
    return {"acked": acked, "total": f["chunk_count"]}


@router.get("/jobs/{job_id}/files/{file_id}/missing")
async def missing_chunks(job_id: str, file_id: str, user: dict = Depends(current_user)):
    db = get_db()
    f = await _get_file(db, await get_job(db, user, job_id), file_id)
    missing = sorted(set(range(f["chunk_count"])) - set(f["acked"]))
    return {"state": f["state"], "chunk_count": f["chunk_count"], "missing": missing}


@router.post("/jobs/{job_id}/files/{file_id}/complete")
async def complete_file(job_id: str, file_id: str, body: CompleteIn, user: dict = Depends(can_operate)):
    """Whole-file check: the target's hash must equal the source's hash."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    f = await _get_file(db, job, file_id)
    if f["state"] != "pending":
        return {"state": f["state"]}
    missing = f["chunk_count"] - len(set(f["acked"]))
    if missing:
        raise HTTPException(409, f"{missing} chunks are still missing")
    if body.target_sha256 == f["sha256"]:
        await db.files.update_one({"_id": file_id}, {"$set": {"state": "verified", "target_sha256": body.target_sha256,
                                                              "verified_at": now().isoformat()}})
        return {"state": "verified"}
    attempts = f["attempts"] + 1
    if attempts >= settings.max_file_attempts:
        await db.files.update_one({"_id": file_id}, {"$set": {"state": "failed", "attempts": attempts,
                                                              "fail_reason": "hash mismatch after 3 attempts"}})
        await audit.record(db, job["org_id"], user["_id"], "file_failed", job_id,
                           {"path": f["path"], "reason": "hash mismatch after 3 attempts"})
        return {"state": "failed"}
    # Mismatch: clear progress so the whole file is sent again.
    await db.files.update_one({"_id": file_id}, {"$set": {"attempts": attempts, "acked": []}})
    return {"state": "retry", "attempts": attempts}


@router.post("/jobs/{job_id}/files/{file_id}/fail")
async def fail_file(job_id: str, file_id: str, body: FailIn, user: dict = Depends(can_operate)):
    """The device reports a file it cannot send, for example unreadable or deleted."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    f = await _get_file(db, job, file_id)
    if f["state"] == "verified":
        raise HTTPException(409, "File is already verified")
    await db.files.update_one({"_id": file_id}, {"$set": {"state": "failed", "fail_reason": body.reason}})
    await audit.record(db, job["org_id"], user["_id"], "file_failed", job_id, {"path": f["path"], "reason": body.reason})
    return {"state": "failed"}


@router.get("/jobs/{job_id}/resume")
async def resume_state(job_id: str, skip: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500), user: dict = Depends(current_user)):
    """After a disconnect: the unfinished files and exactly which chunks each still needs.
    Before the plan is approved, files that wait for an admin's approval are listed too: approving sends them."""
    db = get_db()
    job = await get_job(db, user, job_id)
    query = {"job_id": job["_id"], "state": "pending",
             "decision": {"$in": ["transfer", "pending_approval"]} if job["status"] == "planned" else "transfer"}
    remaining = await db.files.count_documents(query)
    files = []
    async for f in db.files.find(query).sort("path", 1).skip(skip).limit(limit):
        files.append({"file_id": f["_id"], "path": f["path"], "size": f["size"], "sha256": f["sha256"],
                      "encrypt_required": f.get("encrypt_required", False), "chunk_count": f["chunk_count"],
                      "missing": sorted(set(range(f["chunk_count"])) - set(f["acked"]))})
    return {"status": job["status"], "remaining_files": remaining, "files": files}


@router.get("/jobs/{job_id}/progress")
async def progress(job_id: str, user: dict = Depends(current_user)):
    db = get_db()
    job = await get_job(db, user, job_id)
    out = {"pending": {"files": 0, "bytes": 0}, "verified": {"files": 0, "bytes": 0}, "failed": {"files": 0, "bytes": 0}}
    async for f in db.files.find({"job_id": job_id, "decision": "transfer"}, {"size": 1, "state": 1}):
        out[f["state"]]["files"] += 1
        out[f["state"]]["bytes"] += f["size"]
    total = sum(b["bytes"] for b in out.values())
    out["percent"] = round(100 * out["verified"]["bytes"] / total, 1) if total else 100.0
    out["status"] = job["status"]
    return out


@router.post("/jobs/{job_id}/finish")
async def finish_job(job_id: str, user: dict = Depends(can_operate)):
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    pending = await db.files.count_documents({"job_id": job_id, "decision": "transfer", "state": "pending"})
    if pending:
        raise HTTPException(409, f"{pending} files are not yet verified or failed")
    failed = await db.files.count_documents({"job_id": job_id, "state": "failed"})
    status = "completed_with_errors" if failed else "completed"
    await db.jobs.update_one({"_id": job_id}, {"$set": {"status": status, "finished_at": now().isoformat()}})
    job = await get_job(db, user, job_id)
    await audit.record(db, job["org_id"], user["_id"], "transfer_finished", job_id, {"status": status, "failed_files": failed})
    data = await report.build(db, job)
    await db.reports.replace_one({"_id": job_id}, {"_id": job_id, "org_id": job["org_id"], **data}, upsert=True)
    await audit.record(db, job["org_id"], user["_id"], "report_generated", job_id, {"audit_head": data["audit"]["head"]})
    return {"status": status, "failed_files": failed, "recommendations": data["recommendations"]}


async def _report(db, user: dict, job_id: str) -> dict:
    await get_job(db, user, job_id)
    data = await db.reports.find_one({"_id": job_id})
    if not data:
        raise HTTPException(404, "No report yet; finish the job first")
    return data


@router.get("/jobs/{job_id}/report")
async def read_report(job_id: str, user: dict = Depends(current_user)):
    return await _report(get_db(), user, job_id)


@router.get("/jobs/{job_id}/report.html", response_class=HTMLResponse)
async def read_report_html(job_id: str, user: dict = Depends(current_user)):
    return report.render_html(await _report(get_db(), user, job_id))


@router.get("/jobs/{job_id}/report.pdf")
async def read_report_pdf(job_id: str, user: dict = Depends(current_user)):
    html = report.render_html(await _report(get_db(), user, job_id))
    try:
        pdf = await asyncio.to_thread(report.render_pdf, html)
    except report.PdfUnavailable as e:
        raise HTTPException(503, str(e))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="migration-report-{job_id[:8]}.pdf"'})


@router.post("/jobs/{job_id}/wipe/authorize")
async def authorize_wipe(job_id: str, body: ConfirmIn, user: dict = Depends(can_operate)):
    """Allow the source to be erased. Only after every approved file is verified."""
    db = get_db()
    job = await get_job(db, user, job_id)
    if job["status"] != "completed":
        raise HTTPException(409, "Wipe is allowed only when the job completed with no failed files")
    if not body.confirm:
        raise HTTPException(400, "Explicit confirmation is required")
    await db.jobs.update_one({"_id": job_id}, {"$set": {"wipe": "authorized"}})
    await audit.record(db, job["org_id"], user["_id"], "wipe_authorized", job_id, {"device_id": job["source_device_id"]})
    return {"wipe": "authorized", "device_id": job["source_device_id"]}


@router.post("/jobs/{job_id}/wipe/certificate")
async def wipe_certificate(job_id: str, user: dict = Depends(can_operate)):
    """The device reports the erase is done; the backend issues the certificate."""
    db = get_db()
    job = await get_job(db, user, job_id)
    if job.get("wipe") != "authorized":
        raise HTTPException(409, "Wipe has not been authorised for this job")
    verified = await db.files.count_documents({"job_id": job_id, "state": "verified"})
    event = await audit.record(db, job["org_id"], user["_id"], "wipe_reported", job_id, {"device_id": job["source_device_id"]})
    cert = {"_id": new_id(), "org_id": job["org_id"], "job_id": job_id, "device_id": job["source_device_id"],
            "issued_at": now().isoformat(), "files_verified_before_wipe": verified,
            "audit_seq": event["seq"], "audit_hash": event["hash"],
            "basis": "Erase reported by the device app after a fully verified migration."}
    await db.certificates.insert_one(cert)
    await db.jobs.update_one({"_id": job_id}, {"$set": {"wipe": "certified"}})
    return public(cert)
