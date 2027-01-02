from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from typing import Literal

from pymongo import UpdateOne

from .. import background, cloudauth, audit, cloudcopy, health, organize
from .. import connectors  # noqa: F401  (registers the built-in connectors)
from ..security import MANAGES, can_operate, current_user, new_id, now
from .jobs import get_db, get_job, _need

router = APIRouter(tags=["cloud"])


async def _close(p):
    if hasattr(p, "aclose"):
        await p.aclose()


async def _token(user: dict, provider: str, token: str | None, connection_id: str | None, write: bool = False) -> str:
    """Either a one-off token from the caller, or a saved connection (signed in earlier through /oauth/start).
    A token can belong to any account, so only those who may connect accounts may send one. Others use the accounts an admin connected."""
    if bool(token) == bool(connection_id):
        raise HTTPException(400, "Send either a token or a connection_id, not both")
    if token:
        if user["role"] not in MANAGES:
            raise HTTPException(403, "Only the owner and admins can use an account that is not connected here")
        return token
    db = get_db()
    conn = await db.cloud_connections.find_one({"_id": connection_id, "org_id": user["org_id"]})
    if not conn:
        raise HTTPException(404, "Connection not found")
    if conn["provider"] != provider:
        raise HTTPException(409, f"That connection is for {conn['provider']}, not {provider}")
    if write and conn["access"] != "full":
        raise HTTPException(409, "This connection was made with read-only access. Reconnect it with full access to copy into it.")
    return await cloudauth.credential(db, conn)


async def _provider(user: dict, provider: str, token: str | None, connection_id: str | None, write: bool = False):
    secret = await _token(user, provider, token, connection_id, write)
    db = get_db()
    conn = await db.cloud_connections.find_one({"_id": connection_id, "org_id": user["org_id"]}) if connection_id else None
    return cloudcopy.make_provider(provider, secret, cloudauth.renewer(db, conn) if conn else None)


class ScanIn(BaseModel):
    source_token: str | None = Field(None, min_length=1, max_length=4096)
    source_connection_id: str | None = None
    hash_missing: bool = False
    export_google_native: bool = False       # opt in: convert Google Docs/Sheets/Slides to Word/Excel/PowerPoint (unverified)


class RelayIn(BaseModel):
    source_token: str | None = Field(None, min_length=1, max_length=4096)
    target_token: str | None = Field(None, min_length=1, max_length=4096)
    source_connection_id: str | None = None
    target_connection_id: str | None = None
    confirm_server_relay: bool = False
    max_files: int = Field(1000, ge=1, le=5000)
    export_google_native: bool = False       # must match the scan, so the same files are exported


@router.post("/jobs/{job_id}/cloud/scan")
async def cloud_scan(job_id: str, body: ScanIn, user: dict = Depends(can_operate)):
    """Lists the source cloud and builds the manifest. Uses an account an admin connected or, for the owner and admins, a one-off token (never stored)."""
    job = await get_job(get_db(), user, job_id)
    _need(job, "created", "scanning")
    if job.get("source_type") != "cloud":
        raise HTTPException(409, "This job's source is not a cloud")
    src = await _provider(user, job["source_cloud_provider"], body.source_token, body.source_connection_id)
    if body.export_google_native and hasattr(src, "export_native"):
        src.export_native = True
    try:
        result = await cloudcopy.scan(job_id, user, src, body.hash_missing, job["chunk_size"])
    finally:
        await _close(src)
    # Kept so that the plan can be opened again later, on any device, and started with the same account and choice.
    await get_db().jobs.update_one({"_id": job_id}, {"$set": {"source_connection_id": body.source_connection_id, "export_google_native": body.export_google_native}})
    return result


@router.post("/jobs/{job_id}/cloud/relay")
async def cloud_relay(job_id: str, body: RelayIn, user: dict = Depends(can_operate)):
    """Copies approved files cloud to cloud through this server's memory. The caller must confirm that content passes through it."""
    if not body.confirm_server_relay:
        raise HTTPException(400, "Confirm that file content will pass through this server (confirm_server_relay=true)")
    job = await get_job(get_db(), user, job_id)
    if job.get("source_type") != "cloud":
        raise HTTPException(409, "This job's source is not a cloud")
    src = await _provider(user, job["source_cloud_provider"], body.source_token, body.source_connection_id)
    dst = await _provider(user, job["cloud_provider"], body.target_token, body.target_connection_id, write=True)
    if body.export_google_native and hasattr(src, "export_native"):
        src.export_native = True
    try:
        return await cloudcopy.relay(job_id, user, src, dst, max_files=body.max_files)
    finally:
        await _close(src)
        await _close(dst)


class HealthIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    token: str | None = Field(None, min_length=1, max_length=4096)
    connection_id: str | None = None
    idle_days: int = Field(365, ge=30, le=3650)


@router.post("/cloud/health-check")
async def health_check(body: HealthIn, user: dict = Depends(can_operate)):
    """Right after connecting: reads file metadata only (nothing downloaded, changed or deleted) and reports duplicates,
    same-name files, idle files by age and junk, with how much a migration could skip. The token is used in memory only."""
    prov = await _provider(user, body.provider, body.token, body.connection_id)
    try:
        files = [f async for f in prov.list_files()]
        skipped = getattr(prov, "skipped_native", 0)
    finally:
        await _close(prov)
    result = health.evaluate(files, now(), body.idle_days, skipped)
    db = get_db()
    doc = {"_id": new_id(), "org_id": user["org_id"], "created_by": user["_id"], "provider": body.provider,
           "created_at": now(), "result": result}
    await db.health_reports.insert_one(doc)
    await audit.record(db, user["org_id"], user["_id"], "cloud_health_check", doc["_id"],
                       {"provider": body.provider, "files": result["scanned"]["files"], "idle_days": body.idle_days})
    return {"id": doc["_id"], **result}


@router.get("/cloud/health-check/{report_id}")
async def get_health_check(report_id: str, user: dict = Depends(current_user)):
    doc = await get_db().health_reports.find_one({"_id": report_id, "org_id": user["org_id"]})
    if not doc:
        raise HTTPException(404, "Report not found")
    return {"id": doc["_id"], "provider": doc["provider"], "created_at": doc["created_at"], **doc["result"]}


class OrganizeIn(BaseModel):
    layout: Literal["keep", "by_type", "by_type_year"] = "keep"
    preview: bool = True          # true: show the folder tree only; false: save it as the destination layout


@router.post("/jobs/{job_id}/organize")
async def organize_job(job_id: str, body: OrganizeIn, user: dict = Depends(can_operate)):
    """Choose how files are laid out in the DESTINATION cloud (the source is never changed). Run it after analysis and
    before the plan is approved. `preview` shows the resulting folders and any name clashes without saving anything."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "planned")
    if job.get("source_type") not in ("cloud", "local") or job.get("target_type") != "cloud":
        raise HTTPException(409, "Layouts apply to jobs that copy into a cloud or server only")
    docs = [f async for f in db.files.find({"job_id": job_id, "decision": {"$in": ["transfer", "pending_approval"]}}, {"path": 1, "size": 1, "modified_at": 1})]
    mapping = organize.plan_paths(docs, body.layout)
    sizes = {f["path"]: f["size"] for f in docs}
    renamed = [{"from": src, "to": dst} for src, dst in mapping.items()
               if body.layout != "keep" and dst.rsplit("/", 1)[-1] != src.rsplit("/", 1)[-1]]
    result = {"layout": body.layout, "files": len(docs), "folders": organize.tree(mapping, sizes),
              "renamed_to_avoid_clash": len(renamed), "renamed_examples": renamed[:20],
              "sample": [{"from": s, "to": d} for s, d in list(mapping.items())[:10]], "saved": False}
    if body.preview:
        return result
    if docs:
        await db.files.bulk_write([UpdateOne({"_id": f["_id"]}, {"$set": {"target_path": mapping[f["path"]]}}) for f in docs],
                                  ordered=False)
    await db.jobs.update_one({"_id": job_id}, {"$set": {"layout": body.layout, "renamed_to_avoid_clash": len(renamed)}})
    await audit.record(db, user["org_id"], user["_id"], "layout_chosen", job_id,
                       {"layout": body.layout, "files": len(docs), "renamed_to_avoid_clash": len(renamed)})
    return {**result, "saved": True}


# ---- Copy on the server, so it carries on after the app is closed ----

class BackgroundIn(BaseModel):
    source_connection_id: str
    target_connection_id: str
    confirm_server_relay: bool = False
    export_google_native: bool = False


def _run_public(r: dict) -> dict:
    return {k: r.get(k) for k in ("status", "verified", "failed", "remaining", "resume_at", "error", "started_at", "updated_at")}


@router.post("/jobs/{job_id}/cloud/relay/background")
async def relay_in_background(job_id: str, body: BackgroundIn, user: dict = Depends(can_operate)):
    """Starts (or continues) the copy on the server. Needs saved connections, because a one-off token would not outlive this request."""
    if not body.confirm_server_relay:
        raise HTTPException(400, "Confirm that file content will pass through this server (confirm_server_relay=true)")
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    if job.get("source_type") != "cloud" or job.get("target_type") != "cloud":
        raise HTTPException(409, "Background copy is only for cloud-to-cloud jobs")
    conns = []
    for cid, provider, write in ((body.source_connection_id, job["source_cloud_provider"], False), (body.target_connection_id, job["cloud_provider"], True)):
        await _token(user, provider, None, cid, write=write)            # same checks as a normal copy; the token itself is discarded
        conns.append(await db.cloud_connections.find_one({"_id": cid, "org_id": user["org_id"]}))
    run = await background.start(job, user, conns[0], conns[1], body.export_google_native)
    await audit.record(db, job["org_id"], user["_id"], "cloud_background_started", job_id, {"source": conns[0]["provider"], "target": conns[1]["provider"]})
    return _run_public(run)


@router.get("/jobs/{job_id}/cloud/relay/background")
async def background_status(job_id: str, user: dict = Depends(current_user)):
    db = get_db()
    await get_job(db, user, job_id)
    run = await db.bg_runs.find_one({"_id": job_id, "org_id": user["org_id"]})
    return _run_public(run) if run else {"status": "none"}


@router.delete("/jobs/{job_id}/cloud/relay/background")
async def background_cancel(job_id: str, user: dict = Depends(can_operate)):
    """Stops after the file being copied. Files already verified stay verified, and the copy can be continued later."""
    db = get_db()
    await get_job(db, user, job_id)
    r = await db.bg_runs.update_one({"_id": job_id, "org_id": user["org_id"], "status": {"$in": ["running", "paused_quota"]}}, {"$set": {"status": "cancelling"}})
    if not r.modified_count:
        raise HTTPException(409, "No background copy is running for this job")
    await audit.record(db, user["org_id"], user["_id"], "cloud_background_cancelled", job_id)
    return {"cancelling": True}


@router.post("/jobs/{job_id}/cloud/relay/background/continue")
async def background_continue(job_id: str, user: dict = Depends(can_operate)):
    """Continues a stopped, failed or interrupted copy with the same accounts it was started with."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "transferring")
    run = await db.bg_runs.find_one({"_id": job_id, "org_id": user["org_id"]})
    if not run:
        raise HTTPException(404, "This job has no server copy to continue")
    if run["status"] in background.ACTIVE or background.is_active(job_id):
        raise HTTPException(409, "The copy is already running")
    conns = []
    for key, provider, write in (("source_connection_id", job["source_cloud_provider"], False), ("target_connection_id", job["cloud_provider"], True)):
        await _token(user, provider, None, run[key], write=write)      # the accounts may have been removed or downgraded since
        conns.append(await db.cloud_connections.find_one({"_id": run[key], "org_id": user["org_id"]}))
    new = await background.start(job, user, conns[0], conns[1], run.get("export_google_native", False))
    await audit.record(db, job["org_id"], user["_id"], "cloud_background_started", job_id, {"source": conns[0]["provider"], "target": conns[1]["provider"], "continued": True})
    return _run_public(new)


@router.get("/moves")
async def moves(user: dict = Depends(current_user)):
    """Every copy this workspace has started, newest first, with how far each has got."""
    from ..localupload import uploading              # that module imports this one
    db = get_db()
    out = []
    jobs = [j async for j in db.jobs.find({"org_id": user["org_id"], "target_type": "cloud"}).sort("created_at", -1).limit(50)]
    live = await uploading(db, [j["_id"] for j in jobs if j["status"] == "transferring"])
    for job in jobs:
        buckets = {"pending": [0, 0], "verified": [0, 0], "failed": [0, 0]}
        async for f in db.files.find({"job_id": job["_id"], "decision": "transfer"}, {"size": 1, "state": 1}):
            buckets[f["state"]][0] += 1
            buckets[f["state"]][1] += f["size"]
        total = sum(b[1] for b in buckets.values())
        run = await db.bg_runs.find_one({"_id": job["_id"]})
        out.append({"id": job["_id"], "created_at": job.get("created_at"), "status": job["status"],
                    "from": job.get("source_cloud_provider") or ("this_device" if job.get("source_type") == "local" else "device"),
                    "to": job.get("cloud_provider"), "from_device": job.get("source_type") == "local",
                    "files": {k: v[0] for k, v in buckets.items()}, "bytes": {k: v[1] for k, v in buckets.items()},
                    "percent": round(100 * buckets["verified"][1] / total, 1) if total else 0.0,
                    "needs_approval": await db.files.count_documents({"job_id": job["_id"], "decision": "pending_approval"}),
                    "uploading": job["_id"] in live,
                    "copy": _run_public(run) if run else None})
    return out
