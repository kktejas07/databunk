"""Server-side copy for big moves: the copy keeps going after the app is closed.

One asyncio task per job in this server process. Each batch builds fresh providers from the saved connections (access tokens
last about an hour, so a long run must fetch new ones), copies up to BATCH files, and records progress in `bg_runs`. A provider
quota pauses the run and it resumes by itself. Nothing is held only in memory except the task itself: if the server restarts,
the run is marked "interrupted" and the person taps Continue. The copy is resumable, so no verified file is copied again.
Single process only, like the audit chain. Needs saved connections (a one-off token would not outlive the request).
"""
import asyncio

from fastapi import HTTPException

from . import cloudauth, cloudcopy
from . import connectors  # noqa: F401  (registers the built-in connectors)
from .db import get_db
from .routers import jobs as J
from .security import RUNS_MOVES, now

BATCH = 100
POLL_SECONDS = 5
MAX_PAUSE_SECONDS = 3600
_tasks: dict[str, asyncio.Task] = {}
_starting: set[str] = set()                          # between the check and the task, so that two people pressing at once start one copy
ACTIVE = ("running", "paused_quota", "cancelling")


async def _sleep(seconds: float) -> None:           # replaced in tests
    await asyncio.sleep(seconds)


async def mark_interrupted(db) -> int:
    """At startup: tasks from a previous process are gone, so say so instead of showing 'running' forever."""
    r = await db.bg_runs.update_many({"status": {"$in": list(ACTIVE)}}, {"$set": {"status": "interrupted", "updated_at": now().isoformat()}})
    return r.modified_count


def is_active(job_id: str) -> bool:
    t = _tasks.get(job_id)
    return bool(t and not t.done())


async def join(job_id: str) -> None:                # for tests
    t = _tasks.get(job_id)
    if t:
        await asyncio.gather(t, return_exceptions=True)


async def start(job: dict, user: dict, src_conn: dict, dst_conn: dict, export_native: bool) -> dict:
    db = get_db()
    if is_active(job["_id"]) or job["_id"] in _starting:
        raise HTTPException(409, "A background copy is already running for this job")
    _starting.add(job["_id"])
    try:
        return await _start(db, job, user, src_conn, dst_conn, export_native)
    finally:
        _starting.discard(job["_id"])


async def _start(db, job: dict, user: dict, src_conn: dict, dst_conn: dict, export_native: bool) -> dict:
    run = {"_id": job["_id"], "org_id": job["org_id"], "user_id": user["_id"], "status": "running", "source_connection_id": src_conn["_id"],
           "target_connection_id": dst_conn["_id"], "export_google_native": export_native, "started_at": now().isoformat(),
           "updated_at": now().isoformat(), "verified": 0, "failed": 0, "remaining": None, "resume_at": None, "error": None}
    await db.bg_runs.replace_one({"_id": job["_id"]}, run, upsert=True)
    _tasks[job["_id"]] = asyncio.create_task(_run(job["_id"]))
    return run


async def _set(db, job_id: str, **fields):
    await db.bg_runs.update_one({"_id": job_id}, {"$set": {**fields, "updated_at": now().isoformat()}})


async def _cancelled(db, job_id: str) -> bool:
    run = await db.bg_runs.find_one({"_id": job_id})
    return not run or run["status"] == "cancelling"


async def _providers(db, run: dict, job: dict):
    """Fresh providers each batch. Re-checks that the connections still exist and that the target can still be written to."""
    conns = []
    for cid, provider in ((run["source_connection_id"], job["source_cloud_provider"]), (run["target_connection_id"], job["cloud_provider"])):
        c = await db.cloud_connections.find_one({"_id": cid, "org_id": run["org_id"]})
        if not c or c["provider"] != provider:
            raise HTTPException(409, "A connected account was removed, so the copy stopped. Reconnect it and continue.")
        conns.append(c)
    if conns[1]["access"] != "full":
        raise HTTPException(409, "The destination no longer has write access")
    src = cloudcopy.make_provider(job["source_cloud_provider"], await cloudauth.credential(db, conns[0]), cloudauth.renewer(db, conns[0]))
    if run.get("export_google_native") and hasattr(src, "export_native"):
        src.export_native = True
    dst = cloudcopy.make_provider(job["cloud_provider"], await cloudauth.credential(db, conns[1]), cloudauth.renewer(db, conns[1]))
    return src, dst


async def _close(p):
    if hasattr(p, "aclose"):
        await p.aclose()


async def _run(job_id: str) -> None:
    db = get_db()
    stalls = 0
    try:
        while True:
            run = await db.bg_runs.find_one({"_id": job_id})
            if not run or run["status"] == "cancelling":
                await _set(db, job_id, status="cancelled")
                return
            user = await db.users.find_one({"_id": run["user_id"], "org_id": run["org_id"]})
            if not user or user["role"] not in RUNS_MOVES:
                raise HTTPException(403, "The person who started this copy no longer has access")
            job = await J.get_job(db, user, job_id)
            src, dst = await _providers(db, run, job)
            try:
                r = await cloudcopy.relay(job_id, user, src, dst, max_files=BATCH, should_stop=lambda: _cancelled(db, job_id))
            finally:
                await _close(src)
                await _close(dst)
            await db.bg_runs.update_one({"_id": job_id}, {"$inc": {"verified": r["verified"], "failed": r["failed"]},
                                                          "$set": {"remaining": r["remaining"], "updated_at": now().isoformat()}})
            if r["paused_for_quota"]:
                wait = min(int(r["retry_after_seconds"] or 3600), MAX_PAUSE_SECONDS)
                from datetime import timedelta
                # Only from "running": a cancel that arrived during the batch must not be overwritten.
                await db.bg_runs.update_one({"_id": job_id, "status": "running"}, {"$set": {
                    "status": "paused_quota", "resume_at": (now() + timedelta(seconds=wait)).isoformat(), "updated_at": now().isoformat()}})
                left = wait
                while left > 0 and not await _cancelled(db, job_id):
                    step = min(POLL_SECONDS, left)
                    await _sleep(step)
                    left -= step
                if await _cancelled(db, job_id):
                    await _set(db, job_id, status="cancelled")
                    return
                await db.bg_runs.update_one({"_id": job_id, "status": "paused_quota"}, {"$set": {"status": "running", "resume_at": None}})
                continue
            if r["remaining"] == 0:
                break
            stalls = 0 if (r["verified"] or r["failed"]) else stalls + 1
            if stalls >= 3:
                raise HTTPException(500, "The copy is not making progress")
        await J.finish_job(job_id, user)
        await _set(db, job_id, status="done", remaining=0)
    except asyncio.CancelledError:
        await _set(db, job_id, status="interrupted")
        raise
    except HTTPException as e:
        await _set(db, job_id, status="failed", error=str(e.detail))
    except Exception as e:                           # never put provider text, tokens or paths in the message
        await _set(db, job_id, status="failed", error=f"Unexpected error ({type(e).__name__}). The copy can be continued.")
