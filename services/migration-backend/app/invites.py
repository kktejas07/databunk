"""Invitations to create a workspace, for when SIGNUP is "invite". One per email address, works once, ends after 30 days.
Only a hash of the code is stored, so a copy of the database does not let anyone in.
"""
import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException

from .security import new_id, now

DAYS = 30


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def create(db, email: str) -> str:
    """A new code for this email. An earlier code for the same email stops working."""
    code = secrets.token_urlsafe(24)
    await db.invites.update_one({"email": email}, {
        "$set": {"code_hash": _hash(code), "used": False, "created_at": now().isoformat(),
                 "expires_at": (now() + timedelta(days=DAYS)).isoformat()},
        "$setOnInsert": {"_id": new_id()}}, upsert=True)
    return code


def _open(code: str) -> dict:
    return {"code_hash": _hash(code), "used": False, "expires_at": {"$gt": now().isoformat()}}


async def check(db, code: str | None, email: str) -> None:
    if not code:
        raise HTTPException(403, "Databunk is open to invited people only for now. Use the link in your invitation email.")
    inv = await db.invites.find_one(_open(code.strip()))
    if not inv:
        raise HTTPException(403, "This invitation has ended or was already used. If you have a workspace, sign in instead. Otherwise reply to your invitation email and we will send a new one.")
    if inv["email"] != email:
        raise HTTPException(403, "This invitation is for another email address. Use the address the invitation was sent to.")


async def use(db, code: str) -> None:
    """Takes the invitation in one step, so two sign-ups at the same moment cannot both use it."""
    if not await db.invites.find_one_and_update(_open(code.strip()), {"$set": {"used": True}}):
        raise HTTPException(403, "This invitation was already used.")


async def give_back(db, code: str) -> None:
    """The sign-up failed after the invitation was taken: let the person try again."""
    await db.invites.update_one({"code_hash": _hash(code.strip())}, {"$set": {"used": False}})
