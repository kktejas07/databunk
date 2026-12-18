from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import audit, cloudcopy, health
from .. import connectors  # noqa: F401  (registers the built-in connectors)
from ..security import can_admin, new_id, now
from .jobs import get_db, get_job, _need

router = APIRouter(tags=["cloud"])


async def _close(p):
    if hasattr(p, "aclose"):
        await p.aclose()


class ScanIn(BaseModel):
    source_token: str = Field(min_length=1, max_length=4096)
    hash_missing: bool = False


class RelayIn(BaseModel):
    source_token: str = Field(min_length=1, max_length=4096)
    target_token: str = Field(min_length=1, max_length=4096)
    confirm_server_relay: bool = False
    max_files: int = Field(1000, ge=1, le=5000)


@router.post("/jobs/{job_id}/cloud/scan")
async def cloud_scan(job_id: str, body: ScanIn, user: dict = Depends(can_admin)):
    """Lists the source cloud and builds the manifest. Needs an admin because it uses their cloud access token (never stored)."""
    job = await get_job(get_db(), user, job_id)
    _need(job, "created", "scanning")
    if job.get("source_type") != "cloud":
        raise HTTPException(409, "This job's source is not a cloud")
    src = cloudcopy.make_provider(job["source_cloud_provider"], body.source_token)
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
    src = cloudcopy.make_provider(job["source_cloud_provider"], body.source_token)
    dst = cloudcopy.make_provider(job["cloud_provider"], body.target_token)
    try:
        return await cloudcopy.relay(job_id, user, src, dst, max_files=body.max_files)
    finally:
        await _close(src)
        await _close(dst)


class HealthIn(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    token: str = Field(min_length=1, max_length=4096)
    idle_days: int = Field(365, ge=30, le=3650)


@router.post("/cloud/health-check")
async def health_check(body: HealthIn, user: dict = Depends(can_admin)):
    """Right after connecting: reads file metadata only (nothing downloaded, changed or deleted) and reports duplicates,
    same-name files, idle files by age and junk, with how much a migration could skip. The token is used in memory only."""
    prov = cloudcopy.make_provider(body.provider, body.token)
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
