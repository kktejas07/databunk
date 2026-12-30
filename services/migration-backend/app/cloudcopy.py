"""Cloud-to-cloud copy through this server ("relay").

IMPORTANT: this breaks the platform's usual rule that file content never passes through our servers. Bytes are streamed through
memory one chunk at a time and are never written to disk or logged, but they do leave one provider and enter another via this
server. An admin must confirm that explicitly for each run, and every run is audited.

Provider clients (Google Drive, OneDrive, Dropbox, S3) implement `CloudProvider`. None ships in this build: only the interface,
the copier and an in-memory fake used by the tests. Access tokens are used in memory and never stored. They come either from the caller per run or from a saved connection, where only an
encrypted refresh token is kept (see oauth.py) and a fresh access token is fetched each time.
"""
import asyncio
import hashlib
from dataclasses import dataclass
from typing import AsyncIterator, Awaitable, Callable, Protocol

from fastapi import HTTPException

from . import audit
from .routers import jobs as J


@dataclass
class RemoteFile:
    path: str
    size: int
    sha256: str | None = None       # None when the provider does not report SHA-256
    modified_at: str | None = None
    mime: str | None = None
    accessed_at: str | None = None  # last time the owner opened it, when the provider reports that
    ref: str | None = None          # the provider's own id, for providers where a path does not name exactly one file


class QuotaExceeded(Exception):
    """The provider's daily or rate quota is used up (for example Google Drive's 750 GB per day upload limit)."""
    def __init__(self, retry_after_seconds: int = 3600):
        super().__init__("provider quota exceeded")
        self.retry_after_seconds = retry_after_seconds


class ProviderError(Exception):
    """A transient provider failure (timeout, 5xx). The copier retries a few times, then fails that file."""


class DestinationFull(HTTPException):
    """No room left in the destination account. Stops the run (files stay pending) because waiting does not make room."""
    def __init__(self):
        super().__init__(409, "The destination account is full. Free up space or get more storage, then continue.")


class CloudProvider(Protocol):
    name: str

    def list_files(self) -> AsyncIterator[RemoteFile]: ...
    async def read(self, path: str, offset: int, length: int) -> bytes: ...
    async def start_upload(self, path: str, size: int) -> str: ...
    async def put(self, upload_id: str, offset: int, data: bytes) -> None: ...
    async def finish_upload(self, upload_id: str) -> RemoteFile: ...


# name -> factory(access_token) -> CloudProvider. Real connectors register here; tests register a fake.
PROVIDERS: dict[str, Callable[[str], CloudProvider]] = {}


def make_provider(name: str, token: str, renew: Callable[[], Awaitable[str]] | None = None) -> CloudProvider:
    if name not in PROVIDERS:
        raise HTTPException(501, f"No connector for '{name}' is installed on this server")
    p = PROVIDERS[name](token)
    if renew and hasattr(getattr(p, "_c", None), "renew"):
        p._c.renew = renew
    return p


MAX_PATH = 1024
LEFT_OUT = {
    "native": "Google Docs, Sheets, Slides, Forms and shortcuts (not regular files)",
    "no_hash": "No checksum from the provider",
    "unreadable": "Could not be read",
    "path_too_long": "Folder path is too long",
}


async def scan(job_id: str, user: dict, source: CloudProvider, hash_missing: bool, chunk_size: int, batch: int = 500) -> dict:
    """Lists the source and uploads the manifest. Files the provider has no SHA-256 for are downloaded once to hash them
    (slow and uses quota), only when `hash_missing` is true; otherwise they are listed as skipped."""
    pending: list[J.FileIn] = []
    refs: dict[str, str] = {}
    left: dict[str, dict] = {}
    files = bytes_ = skipped = 0

    def leave_out(kind: str, count: int, names: list[str]):
        """Nothing is dropped silently: what cannot be moved is counted, shown with the plan and listed in the report."""
        if count:
            row = left.setdefault(kind, {"reason": LEFT_OUT[kind], "files": 0, "examples": []})
            row["files"] += count
            row["examples"] = (row["examples"] + names)[:20]

    async def flush(final: bool):
        await J.upload_manifest(job_id, J.ManifestIn(files=pending[:], final=final), user)
        if refs:
            # Written here and not accepted from callers: an id decides which file is read, so only the listing may set it.
            await J.get_db().files.bulk_write([J.UpdateOne({"_id": J._file_id(job_id, p)}, {"$set": {"source_ref": r}})
                                               for p, r in refs.items()], ordered=False)
        pending.clear()
        refs.clear()

    async for rf in source.list_files():
        if len(rf.path) > MAX_PATH:
            leave_out("path_too_long", 1, [rf.path[:200] + "..."])
            continue
        sha = rf.sha256
        if sha is None:
            if not hash_missing:
                skipped += 1
                leave_out("no_hash", 1, [rf.path])
                continue
            h = hashlib.sha256()
            try:
                for off in range(0, rf.size, chunk_size):
                    h.update(await source.read(rf.path, off, min(chunk_size, rf.size - off)))
            except ProviderError:
                leave_out("unreadable", 1, [rf.path])
                continue
            sha = h.hexdigest()
        pending.append(J.FileIn(path=rf.path, size=rf.size, sha256=sha, mime=rf.mime and rf.mime[:120], modified_at=rf.modified_at, accessed_at=rf.accessed_at))
        if rf.ref:
            refs[rf.path] = rf.ref
        files += 1
        bytes_ += rf.size
        if len(pending) >= batch:
            await flush(False)
    await flush(True)
    leave_out("native", getattr(source, "skipped_native", 0), getattr(source, "skipped_names", []))
    rows = list(left.values())
    await J.get_db().jobs.update_one({"_id": job_id}, {"$set": {"left_out": rows}})
    return {"files": files, "bytes": bytes_, "skipped_no_hash": skipped, "left_out": rows}


async def _copy_one(job: dict, f: dict, user: dict, src: CloudProvider, dst: CloudProvider, sleep) -> str:
    """Copies one file chunk by chunk. Returns the file's final state. Reuses the job's chunk, completion and retry rules."""
    job_id, size, chunk = job["_id"], f["size"], job["chunk_size"]
    h = hashlib.sha256()
    if f.get("source_ref") and hasattr(src, "use_ref"):
        src.use_ref(f["path"], f["source_ref"])
    for attempt in range(3):
        try:
            target = f.get("target_path") or f["path"]
            if hasattr(dst, "has") and await dst.has(target, size, f["sha256"]):
                for index in range(f["chunk_count"]):
                    await J.ack_chunk(job_id, f["_id"], J.ChunkIn(index=index), user)
                remote = None
                break
            upload_id = await dst.start_upload(target, size)
            h = hashlib.sha256()
            for index in range(f["chunk_count"]):
                data = await src.read(f["path"], index * chunk, min(chunk, size - index * chunk))
                if len(data) != min(chunk, size - index * chunk):
                    await J.fail_file(job_id, f["_id"], J.FailIn(reason="source changed during copy"), user)
                    return "failed"
                h.update(data)
                await dst.put(upload_id, index * chunk, data)
                await J.ack_chunk(job_id, f["_id"], J.ChunkIn(index=index), user)
            remote = await dst.finish_upload(upload_id)
            break
        except ProviderError:
            if attempt == 2:
                await J.fail_file(job_id, f["_id"], J.FailIn(reason="provider error after 3 attempts"), user)
                return "failed"
            await sleep(2 ** attempt)
    else:  # pragma: no cover
        return "failed"

    if remote is None:
        result = await J.complete_file(job_id, f["_id"], J.CompleteIn(target_sha256=f["sha256"]), user)
        await J.get_db().files.update_one({"_id": f["_id"]}, {"$set": {"verified_by": "already_there"}})
        return result.get("state", "failed")
    if remote.size != size:
        await J.fail_file(job_id, f["_id"], J.FailIn(reason="destination size differs from source"), user)
        return "failed"
    # Prefer the provider's own hash of what it stored; fall back to the hash of the bytes we sent.
    verified_by = "provider_hash" if remote.sha256 else "relay_hash"
    result = await J.complete_file(job_id, f["_id"], J.CompleteIn(target_sha256=remote.sha256 or h.hexdigest()), user)
    if result.get("state") == "verified":
        await J.get_db().files.update_one({"_id": f["_id"]}, {"$set": {"verified_by": verified_by}})
    return result.get("state", "failed")


async def relay(job_id: str, user: dict, src: CloudProvider, dst: CloudProvider, max_files: int = 1000,
                sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                should_stop: Callable[[], Awaitable[bool]] | None = None) -> dict:
    """Copies pending files. Stops cleanly when a provider quota is hit; run it again later to continue."""
    db = J.get_db()
    job = await J.get_job(db, user, job_id)
    J._need(job, "transferring")
    if job.get("source_type") != "cloud" or job.get("target_type") != "cloud":
        raise HTTPException(409, "Relay is only for cloud-to-cloud jobs")
    await audit.record(db, job["org_id"], user["_id"], "cloud_relay_started", job_id,
                       {"source": src.name, "target": dst.name, "content_passes_through_server": True})
    done = failed = 0
    paused = None
    async for f in db.files.find({"job_id": job_id, "decision": "transfer", "state": "pending"}).sort("size", 1).limit(max_files):
        if should_stop and await should_stop():      # checked between files, so "stop" takes effect after the current one
            break
        # A re-run starts a file again from the beginning: upload sessions do not survive a restart.
        await db.files.update_one({"_id": f["_id"]}, {"$set": {"acked": []}})
        f["acked"] = []
        try:
            state = await _copy_one(job, f, user, src, dst, sleep)
        except QuotaExceeded as q:
            paused = q.retry_after_seconds
            break
        done += state == "verified"
        failed += state == "failed"
    remaining = await db.files.count_documents({"job_id": job_id, "decision": "transfer", "state": "pending"})
    if paused is not None:
        await audit.record(db, job["org_id"], user["_id"], "cloud_relay_paused", job_id, {"retry_after_seconds": paused, "remaining": remaining})
    return {"verified": done, "failed": failed, "remaining": remaining, "paused_for_quota": paused is not None,
            "retry_after_seconds": paused}
