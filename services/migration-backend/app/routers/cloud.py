from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from typing import Literal

from pymongo import UpdateOne

from .. import cloudauth, audit, cloudcopy, health, oauth, organize
from .. import connectors  # noqa: F401  (registers the built-in connectors)
from ..security import can_admin, new_id, now
from .jobs import get_db, get_job, _need

router = APIRouter(tags=["cloud"])


async def _close(p):
    if hasattr(p, "aclose"):
        await p.aclose()


async def _token(user: dict, provider: str, token: str | None, connection_id: str | None, write: bool = False) -> str:
    """Either a one-off token from the caller, or a saved connection (signed in earlier through /oauth/start)."""
    if bool(token) == bool(connection_id):
        raise HTTPException(400, "Send either a token or a connection_id, not both")
    if token:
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
async def cloud_scan(job_id: str, body: ScanIn, user: dict = Depends(can_admin)):
    """Lists the source cloud and builds the manifest. Needs an admin because it uses their cloud access token (never stored)."""
    job = await get_job(get_db(), user, job_id)
    _need(job, "created", "scanning")
    if job.get("source_type") != "cloud":
        raise HTTPException(409, "This job's source is not a cloud")
    src = cloudcopy.make_provider(job["source_cloud_provider"], await _token(
        user, job["source_cloud_provider"], body.source_token, body.source_connection_id))
    if body.export_google_native and hasattr(src, "export_native"):
        src.export_native = True
    try:
        return await cloudcopy.scan(job_id, user, src, body.hash_missing, job["chunk_size"])
    finally:
        await _close(src)


@router.post("/jobs/{job_id}/cloud/relay")
async def cloud_relay(job_id: str, body: RelayIn, user: dict = Depends(can_admin)):
    """Copies approved files cloud to cloud through this server's memory. The caller must confirm that content passes through it."""
    if not body.confirm_server_relay:
        raise HTTPException(400, "Confirm that file content will pass through this server (confirm_server_relay=true)")
    job = await get_job(get_db(), user, job_id)
    if job.get("source_type") != "cloud":
        raise HTTPException(409, "This job's source is not a cloud")
    src = cloudcopy.make_provider(job["source_cloud_provider"], await _token(
        user, job["source_cloud_provider"], body.source_token, body.source_connection_id))
    dst = cloudcopy.make_provider(job["cloud_provider"], await _token(
        user, job["cloud_provider"], body.target_token, body.target_connection_id, write=True))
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
async def health_check(body: HealthIn, user: dict = Depends(can_admin)):
    """Right after connecting: reads file metadata only (nothing downloaded, changed or deleted) and reports duplicates,
    same-name files, idle files by age and junk, with how much a migration could skip. The token is used in memory only."""
    prov = cloudcopy.make_provider(body.provider, await _token(user, body.provider, body.token, body.connection_id))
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
async def get_health_check(report_id: str, user: dict = Depends(can_admin)):
    doc = await get_db().health_reports.find_one({"_id": report_id, "org_id": user["org_id"]})
    if not doc:
        raise HTTPException(404, "Report not found")
    return {"id": doc["_id"], "provider": doc["provider"], "created_at": doc["created_at"], **doc["result"]}


class OrganizeIn(BaseModel):
    layout: Literal["keep", "by_type", "by_type_year"] = "keep"
    preview: bool = True          # true: show the folder tree only; false: save it as the destination layout


@router.post("/jobs/{job_id}/organize")
async def organize_job(job_id: str, body: OrganizeIn, user: dict = Depends(can_admin)):
    """Choose how files are laid out in the DESTINATION cloud (the source is never changed). Run it after analysis and
    before the plan is approved. `preview` shows the resulting folders and any name clashes without saving anything."""
    db = get_db()
    job = await get_job(db, user, job_id)
    _need(job, "planned")
    if job.get("source_type") != "cloud" or job.get("target_type") != "cloud":
        raise HTTPException(409, "Layouts apply to cloud-to-cloud jobs only")
    docs = [f async for f in db.files.find({"job_id": job_id, "decision": "transfer"}, {"path": 1, "size": 1, "modified_at": 1})]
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
    await db.jobs.update_one({"_id": job_id}, {"$set": {"layout": body.layout}})
    await audit.record(db, user["org_id"], user["_id"], "layout_chosen", job_id,
                       {"layout": body.layout, "files": len(docs), "renamed_to_avoid_clash": len(renamed)})
    return {**result, "saved": True}
