"""Tamper-evident audit log.

Each event stores the hash of the previous event in the same organisation, so
editing, removing or reordering any event breaks the chain from that point on.
"""
import asyncio
import hashlib
import json

from .security import new_id, now

GENESIS = "0" * 64
_HASHED = ("org_id", "seq", "ts", "actor", "action", "job_id", "detail", "prev_hash")
# One writer at a time per process. Running several API workers needs a MongoDB
# transaction or a single audit-writer service instead (see README).
_lock = asyncio.Lock()


def _digest(event: dict) -> str:
    body = json.dumps(
        {k: event[k] for k in _HASHED}, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(body.encode()).hexdigest()


async def record(db, org_id: str, actor: str, action: str, job_id: str | None = None, detail: dict | None = None) -> dict:
    async with _lock:
        last = await db.audit_events.find_one({"org_id": org_id}, sort=[("seq", -1)])
        event = {
            "_id": new_id(),
            "org_id": org_id,
            "seq": (last["seq"] + 1) if last else 1,
            "ts": now().isoformat(),
            "actor": actor,
            "action": action,
            "job_id": job_id,
            "detail": detail or {},
            "prev_hash": last["hash"] if last else GENESIS,
        }
        event["hash"] = _digest(event)
        await db.audit_events.insert_one(event)
        return event


async def verify(db, org_id: str) -> dict:
    prev, expected_seq, count = GENESIS, 1, 0
    async for event in db.audit_events.find({"org_id": org_id}).sort("seq", 1):
        count += 1
        if (
            event["seq"] != expected_seq
            or event["prev_hash"] != prev
            or _digest(event) != event["hash"]
        ):
            return {"ok": False, "events": count, "broken_at_seq": event["seq"], "head": prev}
        prev, expected_seq = event["hash"], expected_seq + 1
    return {"ok": True, "events": count, "broken_at_seq": None, "head": prev}
