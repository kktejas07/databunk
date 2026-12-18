from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import audit
from ..db import get_db
from ..security import (
    can_admin, current_user, decode_token, hash_password, make_token, new_id, now,
    public, verify_password,
)

router = APIRouter(tags=["auth"])
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class Register(BaseModel):
    email: str = Field(pattern=EMAIL, max_length=254)
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    org_name: str = Field(min_length=1, max_length=120)


class Login(BaseModel):
    email: str
    password: str


class Refresh(BaseModel):
    refresh_token: str


class NewUser(BaseModel):
    email: str = Field(pattern=EMAIL, max_length=254)
    # Leave empty for someone who will only sign in with Google. They can still be given a password later.
    password: str | None = Field(None, min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    role: Literal["admin", "operator", "auditor", "user"]


async def issue_tokens(db, user: dict) -> dict:
    access, _ = make_token(user, "access")
    refresh, jti = make_token(user, "refresh")
    await db.refresh_tokens.insert_one({"_id": jti, "user_id": user["_id"], "created_at": now().isoformat()})
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer"}


@router.post("/auth/register", status_code=201)
async def register(body: Register):
    db = get_db()
    email = body.email.lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(409, "Email already registered")
    org = {"_id": new_id(), "name": body.org_name, "created_at": now().isoformat()}
    user = {
        "_id": new_id(), "org_id": org["_id"], "email": email, "name": body.name,
        "role": "owner", "password": hash_password(body.password), "created_at": now().isoformat(),
    }
    await db.orgs.insert_one(org)
    await db.users.insert_one(user)
    await audit.record(db, org["_id"], user["_id"], "org_created", detail={"org_name": org["name"]})
    return await issue_tokens(db, user)


@router.post("/auth/login")
async def login(body: Login):
    db = get_db()
    user = await db.users.find_one({"email": body.email.lower()})
    if not user or not user.get("password") or not verify_password(body.password, user["password"]):
        raise HTTPException(401, "Wrong email or password")
    await audit.record(db, user["org_id"], user["_id"], "sign_in")
    return await issue_tokens(db, user)


@router.post("/auth/refresh")
async def refresh(body: Refresh):
    db = get_db()
    data = decode_token(body.refresh_token, "refresh")
    # Rotation: a refresh token works once. Deleting it first makes a replay fail.
    used = await db.refresh_tokens.find_one_and_delete({"_id": data["jti"]})
    if not used:
        raise HTTPException(401, "Refresh token already used or revoked")
    user = await db.users.find_one({"_id": data["sub"]})
    if not user:
        raise HTTPException(401, "User no longer exists")
    return await issue_tokens(db, user)


@router.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return public(user)


@router.post("/org/users", status_code=201)
async def add_user(body: NewUser, admin: dict = Depends(can_admin)):
    db = get_db()
    email = body.email.lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(409, "Email already registered")
    user = {
        "_id": new_id(), "org_id": admin["org_id"], "email": email, "name": body.name,
        "role": body.role, "password": hash_password(body.password) if body.password else None, "created_at": now().isoformat(),
    }
    await db.users.insert_one(user)
    await audit.record(db, admin["org_id"], admin["_id"], "user_added",
                       detail={"user_id": user["_id"], "role": body.role, "password_set": bool(body.password)})
    return public(user)
