"""One-time links to set a new password. One per person, works once, ends after a day. Only a hash of the code is stored."""
import hashlib
import secrets
from datetime import timedelta

from .security import new_id, now

HOURS = 24


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def create(db, user: dict) -> str:
    """A new code for this person. An earlier one stops working."""
    code = secrets.token_urlsafe(24)
    await db.password_resets.delete_many({"user_id": user["_id"]})
    await db.password_resets.insert_one({"_id": new_id(), "user_id": user["_id"], "code_hash": _hash(code),
                                         "expires_at": (now() + timedelta(hours=HOURS)).isoformat()})
    return code


async def take(db, code: str) -> dict | None:
    """Uses the code up in one step, so it cannot work twice."""
    return await db.password_resets.find_one_and_delete({"code_hash": _hash(code.strip()), "expires_at": {"$gt": now().isoformat()}})
