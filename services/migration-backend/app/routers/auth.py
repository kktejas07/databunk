import hashlib
import hmac
import ipaddress
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from .. import audit, invites, resets
from ..config import settings
from ..db import get_db
from ..security import (
    can_admin, current_user, decode_token, hash_password, make_token, new_id, now,
    public, same_password, verify_password,
)

router = APIRouter(tags=["auth"])
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class Register(BaseModel):
    email: str = Field(pattern=EMAIL, max_length=254)
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=120)
    org_name: str = Field(min_length=1, max_length=120)
    invite: str | None = Field(None, max_length=200)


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


@router.get("/auth/signup")
async def signup_mode():
    return {"invite_only": settings.signup != "open"}


@router.post("/auth/register", status_code=201)
async def register(body: Register, request: Request):
    db = get_db()
    email = body.email.lower()
    invite_only = settings.signup != "open"         # a typing mistake in the setting keeps the door closed
    if invite_only:
        await invites.check(db, body.invite, email)
    if await db.users.find_one({"email": email}):
        raise HTTPException(409, "Email already registered")
    if invite_only:
        await invites.use(db, body.invite)
    org = {"_id": new_id(), "name": body.org_name, "created_at": now().isoformat()}
    user = {
        "_id": new_id(), "org_id": org["_id"], "email": email, "name": body.name,
        "role": "owner", "password": hash_password(body.password), "created_at": now().isoformat(),
    }
    try:
        await db.orgs.insert_one(org)
        await db.users.insert_one(user)
    except Exception:
        if invite_only:
            await invites.give_back(db, body.invite)
        raise
    await audit.record(db, org["_id"], user["_id"], "org_created", detail={"org_name": org["name"]})
    await _remember(db, user, request)
    return await issue_tokens(db, user)


def _network(request: Request) -> str:
    """The caller's address. One home or office gets a whole /64 of IPv6 addresses, so those count as one."""
    host = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return str(ip) if ip.version == 4 else str(ipaddress.ip_network(f"{ip}/64", strict=False))


def _known(request: Request) -> str:
    """A keyed fingerprint of the caller's address, to recognise a place this person signed in from without storing the address."""
    return hmac.new(settings.jwt_secret.encode(), f"known:{_network(request)}".encode(), hashlib.sha256).hexdigest()[:32]


async def _remember(db, user: dict, request: Request):
    """Keeps the last five places. Call it only after a password or a reset link, not for a refresh token:
    a stolen one could push the person's own places off the list."""
    places, here = user.get("known_places") or [], _known(request)
    if places[-1:] != [here]:
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"known_places": [p for p in places if p != here][-4:] + [here]}})


NOBODY = hash_password(new_id())     # checked when there is no password to check, so the answer takes as long either way
SIGNED_IN = "signed in"         # stands in for the address when someone who is signed in changes their password


async def _password_ok(db, email: str, password: str, request: Request, signed_in: bool = False) -> dict:
    """The person with this email and password. Slows down guessing, counted per email AND caller, so a stranger's wrong guesses do
    not keep the real person out. A much higher limit per email holds back guesses from many places at once, and a limit per
    caller holds back one place trying many emails; these two do not apply to a
    place this person signed in from before, nor to someone who is signed in. Unknown emails count the same way, so the answer never
    reveals whether an account exists. A right password clears the count of this caller only."""
    ip = SIGNED_IN if signed_in else _network(request)
    user = await db.users.find_one({"email": email})
    known = signed_in or bool(user and _known(request) in (user.get("known_places") or []))
    # Written down before the password is checked, so guesses sent at the same moment all count.
    attempt = {"_id": new_id(), "email": email, "ip": ip, "at": time.time(), "created": now()}
    await db.login_failures.insert_one(attempt)
    since = time.time() - settings.login_window_seconds
    others = [f async for f in db.login_failures.find(
        {"email": email, "at": {"$gt": since}, "_id": {"$ne": attempt["_id"]}}).sort("at", 1)]
    mine = [f for f in others if f["ip"] == ip]
    limits = [(mine, settings.login_max_failures)]
    if not known:
        place = [f async for f in db.login_failures.find({"ip": ip, "at": {"$gt": since}, "_id": {"$ne": attempt["_id"]}})
                 .sort("at", -1).limit(settings.login_max_failures_place)][::-1]
        limits += [(others, settings.login_max_failures_total), (place, settings.login_max_failures_place)]
    for failures, limit in limits:
        if len(failures) >= limit:
            await db.login_failures.delete_one({"_id": attempt["_id"]})
            wait = max(1, int(failures[-limit]["at"] + settings.login_window_seconds - time.time()))
            raise HTTPException(429, "Too many wrong passwords. Try again later.", headers={"Retry-After": str(wait)})
    stored = user.get("password") if user else None
    if not verify_password(password, stored or NOBODY) or not stored:
        raise HTTPException(401, "Wrong email or password")
    await db.login_failures.delete_many({"email": email, "ip": ip})
    return user


@router.post("/auth/login")
async def login(body: Login, request: Request):
    db = get_db()
    user = await _password_ok(db, body.email.lower(), body.password, request)
    await audit.record(db, user["org_id"], user["_id"], "sign_in")
    await _remember(db, user, request)
    return await issue_tokens(db, user)


async def _new_password(db, user: dict, password: str, action: str, request: Request, seen: dict | None = None) -> dict:
    """Saves the password and ends every other sign-in. The raised version refuses all older tokens, also one being issued right now.
    `seen`: save only if the account still looks like this, so a change with the old password cannot undo a reset."""
    user = await db.users.find_one_and_update({"_id": user["_id"], **(seen or {})}, {
        "$set": {"password": hash_password(password)}, "$inc": {"password_version": 1}}, return_document=ReturnDocument.AFTER)
    if not user:
        raise HTTPException(401, "The password was changed. Sign in again.")
    await db.refresh_tokens.delete_many({"user_id": user["_id"]})
    await db.password_resets.delete_many({"user_id": user["_id"]})
    await db.login_failures.delete_many({"email": user["email"]})
    await audit.record(db, user["org_id"], user["_id"], action)
    await _remember(db, user, request)
    return await issue_tokens(db, user)


class PasswordChange(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)


@router.post("/auth/password")
async def change_password(body: PasswordChange, request: Request, user: dict = Depends(current_user)):
    db = get_db()
    if not user.get("password"):
        raise HTTPException(409, "You sign in with Google and have no password here. Ask for a password link if you want one.")
    try:
        await _password_ok(db, user["email"], body.current, request, signed_in=True)
    except HTTPException as e:
        if e.status_code == 401:                # 401 would make the app think the sign-in itself has ended
            raise HTTPException(400, "The current password is not right.")
        raise
    return await _new_password(db, user, body.new, "password_changed", request, seen={"password_version": user.get("password_version")})


class PasswordReset(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=10, max_length=200)


@router.post("/auth/reset")
async def reset_password(body: PasswordReset, request: Request):
    """Sets a new password with the one-time link that the owner of the service sent (python -m app.beta reset)."""
    db = get_db()
    link = await resets.take(db, body.code)
    user = link and await db.users.find_one({"_id": link["user_id"]})
    if not user:
        raise HTTPException(400, "This link has ended or was already used. Ask for a new one.")
    return await _new_password(db, user, body.password, "password_reset", request)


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
    if not same_password(data, user):
        raise HTTPException(401, "The password was changed. Sign in again.")
    return await issue_tokens(db, user)


@router.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return public(user)


def _only_owner_makes_admins(admin: dict, role: str):
    if role == "admin" and admin["role"] != "owner":
        raise HTTPException(403, "Only the owner can make someone an admin")


@router.post("/org/users", status_code=201)
async def add_user(body: NewUser, admin: dict = Depends(can_admin)):
    db = get_db()
    _only_owner_makes_admins(admin, body.role)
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


# ---- Team: list people, change a role, remove someone. Every change is in the audit chain.

class RoleIn(BaseModel):
    role: Literal["admin", "operator", "auditor", "user"]


def _team_row(u: dict) -> dict:
    return {"id": u["_id"], "email": u["email"], "name": u.get("name"), "role": u["role"], "created_at": u.get("created_at"),
            "sign_in": ["password"] * bool(u.get("password")) + ["google"] * bool(u.get("google_sub"))}


async def _target(db, admin: dict, user_id: str) -> dict:
    """The person being changed, in the same organisation. The owner and yourself are never changed here, and only the owner
    can change an admin, so an admin cannot promote themselves or lock out another admin."""
    u = await db.users.find_one({"_id": user_id, "org_id": admin["org_id"]})
    if not u:
        raise HTTPException(404, "User not found")
    if u["_id"] == admin["_id"]:
        raise HTTPException(409, "You cannot change your own access")
    if u["role"] == "owner":
        raise HTTPException(409, "The owner's access cannot be changed")
    if u["role"] == "admin" and admin["role"] != "owner":
        raise HTTPException(403, "Only the owner can change an admin")
    return u


@router.get("/org/users")
async def list_users(admin: dict = Depends(can_admin)):
    rows = [_team_row(u) async for u in get_db().users.find({"org_id": admin["org_id"]}).sort("created_at", 1)]
    return rows


@router.patch("/org/users/{user_id}/role")
async def change_role(user_id: str, body: RoleIn, admin: dict = Depends(can_admin)):
    db = get_db()
    u = await _target(db, admin, user_id)
    _only_owner_makes_admins(admin, body.role)
    if u["role"] != body.role:
        await db.users.update_one({"_id": u["_id"]}, {"$set": {"role": body.role}})
        await audit.record(db, admin["org_id"], admin["_id"], "user_role_changed",
                           detail={"user_id": u["_id"], "from": u["role"], "to": body.role})
    return _team_row({**u, "role": body.role})


@router.delete("/org/users/{user_id}")
async def remove_user(user_id: str, admin: dict = Depends(can_admin)):
    db = get_db()
    u = await _target(db, admin, user_id)
    await db.users.delete_one({"_id": u["_id"]})
    await db.refresh_tokens.delete_many({"user_id": u["_id"]})      # their sign-in stops working at once
    # An invitation is between the person and Databunk, not this workspace: it stays, and still works.
    for name, q in (("login_failures", {"email": u["email"]}), ("agent_calls", {"user_id": u["_id"]}), ("password_resets", {"user_id": u["_id"]})):
        await db[name].delete_many(q)
    await audit.record(db, admin["org_id"], admin["_id"], "user_removed", detail={"user_id": u["_id"], "role": u["role"]})
    return {"removed": True}
