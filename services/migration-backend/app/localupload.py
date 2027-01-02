"""Upload files from the person's own device into a connected cloud or server.

The app reads files on the phone or computer, makes a SHA-256 for each one before anything is sent, and then sends the file in
chunks. This server writes each chunk straight to the destination and checks the result against the SHA-256 the app declared.
Like the cloud relay, the bytes pass through server memory, one chunk at a time. They are never written to disk or logged.
"""
import asyncio
import hashlib
import time
from dataclasses import dataclass, field
from datetime import timedelta
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from . import audit, cloudcopy
from .cloudcopy import ProviderError, QuotaExceeded
from .routers import jobs as J
from .routers import cloud
from .routers.cloud import _close, _token
from .config import settings
from .security import can_operate, now

router = APIRouter(tags=["local"])

MAX_AGE_SECONDS = 6 * 3600
LEASE_SECONDS = 120            # longer than one chunk takes on a slow line
Window = Header(min_length=16, max_length=64, alias="X-Upload-Window")

# One window at a time sends an upload. The lease says which window, and the lock makes its requests, and a second window's, wait for
# the one being handled, so a file is never started again while it is being closed. Like the sessions below: one server process only.
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _lock(job_id: str) -> asyncio.Lock:
    lock = _locks.get(job_id)
    if lock is None:
        lock = _locks[job_id] = asyncio.Lock()
    return lock


async def _hold(job: dict, user: dict, window: str) -> None:
    """Takes or renews the lease. Refused while another window holds it. Call it with the job's lock held."""
    db = J.get_db()
    held = await db.upload_leases.find_one({"_id": job["_id"]})
    if held and (held["window"], held["user_id"]) != (window, user["_id"]) and held["until"] > time.time():
        raise HTTPException(423, "This upload is running in another window or on another device. Stop it there, or wait two minutes after it was closed.")
    await db.upload_leases.replace_one({"_id": job["_id"]}, {"_id": job["_id"], "org_id": job["org_id"], "user_id": user["_id"], "window": window, "until": time.time() + LEASE_SECONDS,
                                                             "expires": now() + timedelta(seconds=LEASE_SECONDS)}, upsert=True)


async def uploading(db, job_ids: list[str]) -> set[str]:
    return {h["_id"] async for h in db.upload_leases.find({"_id": {"$in": job_ids}, "until": {"$gt": time.time()}})}


@dataclass
class _Session:
    provider: object
    upload_id: str
    next_index: int = 0
    h: "hashlib._Hash" = field(default_factory=hashlib.sha256)
    started: float = 0.0


_sessions: dict[tuple[str, str], _Session] = {}


async def _drop(key: tuple[str, str]) -> None:
    s = _sessions.pop(key, None)
    if s:
        await _close(s.provider)


async def _sweep() -> None:
    for key, s in list(_sessions.items()):
        if time.monotonic() - s.started > MAX_AGE_SECONDS:
            await _drop(key)


class BeginIn(BaseModel):
    target_connection_id: str
    confirm_server_relay: bool = False
    window: str = Field(min_length=16, max_length=64)        # made up by the app: says which window is sending


async def _job(user: dict, job_id: str) -> dict:
    job = await J.get_job(J.get_db(), user, job_id)
    if job.get("source_type") != "local":
        raise HTTPException(409, "This job's source is not files from this device")
    return job


@router.post("/jobs/{job_id}/local/begin")
async def begin(job_id: str, body: BeginIn, user: dict = Depends(can_operate)):
    """Chooses where the files go. Allowed once the plan is approved and the transfer has started."""
    if not body.confirm_server_relay:
        raise HTTPException(400, "Confirm that file content will pass through this server (confirm_server_relay=true)")
    db = J.get_db()
    job = await _job(user, job_id)
    J._need(job, "transferring")
    await _token(user, job["cloud_provider"], None, body.target_connection_id, write=True)   # same checks as a copy: provider, access, finished setup
    async with _lock(job_id):
        await _hold(job, user, body.window)
    await db.jobs.update_one({"_id": job_id}, {"$set": {"local_connection_id": body.target_connection_id}})
    await audit.record(db, job["org_id"], user["_id"], "local_upload_started", job_id,
                       {"target": job["cloud_provider"], "content_passes_through_server": True})
    return {"ok": True}


async def _provider(user: dict, job: dict):
    cid = job.get("local_connection_id")
    if not cid:
        raise HTTPException(409, "Call /local/begin first")
    return await cloud._provider(user, job["cloud_provider"], None, cid, write=True)


@router.put("/jobs/{job_id}/local/files/{file_id}/chunks/{index}")
async def put_chunk(job_id: str, file_id: str, index: int, request: Request, window: str = Window, user: dict = Depends(can_operate)):
    """Chunks go in order. Chunk 0 starts the file over. Sending the chunk that was just stored again is harmless."""
    db = J.get_db()
    job = await _job(user, job_id)
    J._need(job, "transferring")
    f = await J._get_file(db, job, file_id)
    if f["state"] != "pending":
        raise HTTPException(409, f"File is already {f['state']}")
    if index < 0 or index >= f["chunk_count"]:
        raise HTTPException(400, f"Chunk index out of range; file has {f['chunk_count']} chunks")
    size, chunk = f["size"], job["chunk_size"]
    expected = min(chunk, size - index * chunk)
    declared = request.headers.get("content-length")
    if (declared and declared.isdigit() and int(declared) > min(settings.max_chunk_bytes, expected)) or expected > settings.max_chunk_bytes:
        raise HTTPException(413, "Chunk is larger than allowed")      # refused before the body is read into memory
    data = bytearray()
    async for piece in request.stream():             # the length header may be missing, so stop reading once it is too much
        data += piece
        if len(data) > expected:
            raise HTTPException(413, "Chunk is larger than allowed")
    data = bytes(data)
    if len(data) != expected:
        raise HTTPException(400, "Chunk has the wrong length")
    async with _lock(job_id):
        await _hold(job, user, window)
        job = await _job(user, job_id)               # both may have changed while the chunk was on its way
        J._need(job, "transferring")
        f = await J._get_file(db, job, file_id)
        if f["state"] != "pending":
            raise HTTPException(409, f"File is already {f['state']}")
        return await _store(db, user, job, f, index, data)


async def _already_there(prov, user: dict, job: dict, f: dict) -> bool:
    """An upload that broke off after its last piece left the file behind. Drive would keep a second copy next to it."""
    if not hasattr(prov, "has") or not await prov.has(f.get("target_path") or f["path"], f["size"], f["sha256"]):
        return False
    db = J.get_db()
    await db.files.update_one({"_id": f["_id"]}, {"$set": {"acked": list(range(f["chunk_count"]))}})
    await J.complete_file(job["_id"], f["_id"], J.CompleteIn(target_sha256=f["sha256"]), user)
    await db.files.update_one({"_id": f["_id"]}, {"$set": {"verified_by": "already_there"}})
    return True


async def _store(db, user: dict, job: dict, f: dict, index: int, data: bytes) -> dict:
    job_id, file_id, size, chunk = job["_id"], f["_id"], f["size"], job["chunk_size"]
    key = (job_id, file_id)
    if index == 0:
        await _sweep()
        await _drop(key)
        await db.files.update_one({"_id": file_id}, {"$set": {"acked": []}})
        prov = await _provider(user, job)
        try:
            if await _already_there(prov, user, job, f):
                await _close(prov)
                return {"stored": index, "state": "verified"}
            _sessions[key] = _Session(prov, await prov.start_upload(f.get("target_path") or f["path"], size), started=time.monotonic())
        except QuotaExceeded as q:
            await _close(prov)
            raise HTTPException(429, "The destination's limits are reached. Try again later.", headers={"Retry-After": str(q.retry_after_seconds)})
        except ProviderError:
            await _close(prov)
            raise HTTPException(502, "The destination did not accept the file. Try again.")
    s = _sessions.get(key)
    if s is None:
        raise HTTPException(409, "The upload was reset on the server. Start this file again from the first chunk.")
    if index == s.next_index - 1:
        return {"stored": index, "repeat": True}
    if index != s.next_index:
        raise HTTPException(409, f"Expected chunk {s.next_index}. Start this file again from the first chunk.")
    try:
        await s.provider.put(s.upload_id, index * chunk, data)
    except QuotaExceeded as q:
        raise HTTPException(429, "The destination's limits are reached. Try again later.", headers={"Retry-After": str(q.retry_after_seconds)})
    except ProviderError:
        raise HTTPException(502, "The destination did not accept the chunk. Try again.")
    s.h.update(data)
    s.next_index += 1
    await J.ack_chunk(job_id, file_id, J.ChunkIn(index=index), user)
    return {"stored": index}


@router.post("/jobs/{job_id}/local/files/{file_id}/finish")
async def finish(job_id: str, file_id: str, window: str = Window, user: dict = Depends(can_operate)):
    """Closes the upload and compares what the destination holds with the SHA-256 the app declared."""
    async with _lock(job_id):
        job = await _job(user, job_id)
        J._need(job, "transferring")
        await _hold(job, user, window)
        result = await _finish(user, job, file_id)
        await _hold(job, user, window)                     # closing a large file can take longer than the lease
        return result


async def _finish(user: dict, job: dict, file_id: str) -> dict:
    db, job_id = J.get_db(), job["_id"]
    f = await J._get_file(db, job, file_id)
    if f["state"] != "pending":
        return {"state": f["state"]}
    key = (job_id, file_id)
    s = _sessions.get(key)
    if s is None and f["chunk_count"] == 0:       # an empty file has no chunks, so no session was started
        prov = await _provider(user, job)
        try:
            if await _already_there(prov, user, job, f):
                await _close(prov)
                return {"state": "verified"}
            s = _Session(prov, await prov.start_upload(f.get("target_path") or f["path"], 0))
        except QuotaExceeded as q:
            await _close(prov)
            raise HTTPException(429, "The destination's limits are reached. Try again later.", headers={"Retry-After": str(q.retry_after_seconds)})
        except ProviderError:
            await _close(prov)
            raise HTTPException(502, "The destination did not accept the file. Try again.")
    if s is None or s.next_index != f["chunk_count"]:
        raise HTTPException(409, "Not every chunk has arrived. Start this file again from the first chunk.")
    try:
        remote = await s.provider.finish_upload(s.upload_id)
    except ProviderError:
        await _drop(key)
        await J.fail_file(job_id, file_id, J.FailIn(reason="provider error while finishing"), user)
        return {"state": "failed"}
    received = s.h.hexdigest()
    await _drop(key)
    if remote.size != f["size"]:
        await J.fail_file(job_id, file_id, J.FailIn(reason="destination size differs from the file on the device"), user)
        return {"state": "failed"}
    result = await J.complete_file(job_id, file_id, J.CompleteIn(target_sha256=remote.sha256 or received), user)
    if result.get("state") == "verified":
        await db.files.update_one({"_id": file_id}, {"$set": {"verified_by": "provider_hash" if remote.sha256 else "relay_hash"}})
    return result


@router.post("/jobs/{job_id}/local/give-up")
async def give_up(job_id: str, window: str = Window, user: dict = Depends(can_operate)):
    """Ends an upload whose last files cannot be found any more. They are reported as failed, by name; what arrived stays."""
    db = J.get_db()
    async with _lock(job_id):
        job = await _job(user, job_id)
        J._need(job, "transferring")
        await _hold(job, user, window)
        r = await db.files.update_many({"job_id": job_id, "decision": "transfer", "state": "pending"},
                                       {"$set": {"state": "failed", "fail_reason": "not picked again, so it was never uploaded"}})
        for key in [k for k in _sessions if k[0] == job_id]:
            await _drop(key)
        await audit.record(db, job["org_id"], user["_id"], "local_upload_given_up", job_id, {"files": r.modified_count})
    return {"files": r.modified_count}


@router.post("/jobs/{job_id}/local/release")
async def release(job_id: str, window: str = Window, user: dict = Depends(can_operate)):
    """The window paused, finished or is being closed, so another one may go on at once."""
    await _job(user, job_id)
    async with _lock(job_id):
        r = await J.get_db().upload_leases.delete_one({"_id": job_id, "window": window, "user_id": user["_id"]})
    return {"released": r.deleted_count == 1}
