import hashlib
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import audit
from ..config import settings
from ..db import get_db
from ..security import can_operate, current_user, new_id, now, public

router = APIRouter(tags=["devices"])


class DeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    platform: Literal["android", "ios", "windows", "macos", "linux"]
    model: str = Field("", max_length=120)
    os_version: str = Field("", max_length=60)
    storage_total: int = Field(0, ge=0)
    storage_free: int = Field(0, ge=0)


class StorageIn(BaseModel):
    storage_total: int = Field(ge=0)
    storage_free: int = Field(ge=0)


class PairingIn(BaseModel):
    source_device_id: str
    public_key: str | None = Field(None, max_length=200)


class ClaimIn(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")
    target_device_id: str
    public_key: str | None = Field(None, max_length=200)


async def get_device(db, org_id: str, device_id: str) -> dict:
    device = await db.devices.find_one({"_id": device_id, "org_id": org_id})
    if not device:
        raise HTTPException(404, "Device not found")
    return device


def _code_hash(org_id: str, code: str) -> str:
    return hashlib.sha256(f"{org_id}:{code}".encode()).hexdigest()


@router.post("/devices", status_code=201)
async def register_device(body: DeviceIn, user: dict = Depends(can_operate)):
    db = get_db()
    device = {"_id": new_id(), "org_id": user["org_id"], "owner_id": user["_id"],
              "created_at": now().isoformat(), **body.model_dump()}
    await db.devices.insert_one(device)
    await audit.record(db, user["org_id"], user["_id"], "device_registered",
                       detail={"device_id": device["_id"], "platform": body.platform})
    return public(device)


@router.get("/devices")
async def list_devices(user: dict = Depends(current_user)):
    db = get_db()
    return [public(d) async for d in db.devices.find({"org_id": user["org_id"]})]


@router.patch("/devices/{device_id}/storage")
async def update_storage(device_id: str, body: StorageIn, user: dict = Depends(can_operate)):
    db = get_db()
    await get_device(db, user["org_id"], device_id)
    await db.devices.update_one({"_id": device_id}, {"$set": body.model_dump()})
    return public(await get_device(db, user["org_id"], device_id))


@router.post("/pairings", status_code=201)
async def create_pairing(body: PairingIn, user: dict = Depends(can_operate)):
    db = get_db()
    await get_device(db, user["org_id"], body.source_device_id)
    code = f"{secrets.randbelow(10**6):06d}"
    pairing = {
        "_id": new_id(), "org_id": user["org_id"], "created_by": user["_id"],
        "source_device_id": body.source_device_id, "source_public_key": body.public_key,
        "target_device_id": None, "target_public_key": None,
        "code_hash": _code_hash(user["org_id"], code), "status": "open",
        "expires_at": time.time() + settings.pairing_seconds,
    }
    await db.pairings.insert_one(pairing)
    await audit.record(db, user["org_id"], user["_id"], "pairing_created", detail={"pairing_id": pairing["_id"]})
    # The code is returned once and stored only as a hash.
    return {"pairing_id": pairing["_id"], "code": code, "expires_in": settings.pairing_seconds}


@router.post("/pairings/claim")
async def claim_pairing(body: ClaimIn, user: dict = Depends(can_operate)):
    db = get_db()
    window = time.time() - settings.pairing_seconds
    failures = await db.pair_failures.count_documents({"user_id": user["_id"], "at": {"$gt": window}})
    if failures >= settings.pairing_max_failures:
        raise HTTPException(429, "Too many wrong codes. Wait a few minutes and try again.")

    pairing = await db.pairings.find_one(
        {"org_id": user["org_id"], "code_hash": _code_hash(user["org_id"], body.code), "status": "open"}
    )
    if not pairing or pairing["expires_at"] < time.time():
        await db.pair_failures.insert_one({"_id": new_id(), "user_id": user["_id"], "at": time.time(), "created": now()})
        raise HTTPException(404, "Code is wrong or has expired")
    if pairing["source_device_id"] == body.target_device_id:
        raise HTTPException(400, "A device cannot pair with itself")
    await get_device(db, user["org_id"], body.target_device_id)

    claimed = await db.pairings.update_one(
        {"_id": pairing["_id"], "status": "open"},
        {"$set": {"status": "claimed", "target_device_id": body.target_device_id,
                  "target_public_key": body.public_key, "claimed_at": now().isoformat()}},
    )
    if not claimed.modified_count:
        raise HTTPException(409, "Another device used this code first. Make a new code.")
    await audit.record(db, user["org_id"], user["_id"], "pairing_claimed",
                       detail={"pairing_id": pairing["_id"], "target_device_id": body.target_device_id})
    return {
        "pairing_id": pairing["_id"],
        "source_device_id": pairing["source_device_id"],
        "target_device_id": body.target_device_id,
        "source_public_key": pairing["source_public_key"],
        "target_public_key": body.public_key,
    }


@router.get("/pairings/{pairing_id}")
async def get_pairing(pairing_id: str, user: dict = Depends(can_operate)):
    """Lets the source device collect the target's public key once the code has been claimed. Never returns the code."""
    db = get_db()
    p = await db.pairings.find_one({"_id": pairing_id, "org_id": user["org_id"]})
    if not p:
        raise HTTPException(404, "Pairing not found")
    return {"pairing_id": p["_id"], "status": p["status"], "source_device_id": p["source_device_id"],
            "target_device_id": p.get("target_device_id"), "source_public_key": p.get("source_public_key"),
            "target_public_key": p.get("target_public_key"), "expired": p["expires_at"] < time.time() and p["status"] == "open"}
