from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import cloudcopy
from .. import connectors  # noqa: F401  (registers the built-in connectors)
from ..security import can_admin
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
