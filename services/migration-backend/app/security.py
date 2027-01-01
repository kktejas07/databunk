import base64
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import get_db

ROLES = ("owner", "admin", "operator", "auditor", "user")
_bearer = HTTPBearer(auto_error=False)


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${_b64(salt)}${_b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(dk, expected)


def make_token(user: dict, kind: str) -> tuple[str, str]:
    jti = new_id()
    life = (
        timedelta(minutes=settings.access_minutes)
        if kind == "access"
        else timedelta(days=settings.refresh_days)
    )
    payload = {
        "sub": user["_id"],
        "org": user["org_id"],
        "role": user["role"],
        "kind": kind,
        "pv": user.get("password_version", 0),
        "jti": jti,
        "exp": now() + life,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256"), jti


def same_password(data: dict, user: dict) -> bool:
    """False for a token made before the person's last password change or reset."""
    return data.get("pv", 0) == user.get("password_version", 0)


def decode_token(token: str, kind: str) -> dict:
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    if data.get("kind") != kind:
        raise HTTPException(401, "Wrong token type")
    return data


async def current_user(creds: HTTPAuthorizationCredentials = Depends(_bearer)) -> dict:
    if creds is None:
        raise HTTPException(401, "Missing bearer token")
    data = decode_token(creds.credentials, "access")
    # Load the user on every request so a role change or removal takes effect at once.
    user = await get_db().users.find_one({"_id": data["sub"]})
    if not user:
        raise HTTPException(401, "User no longer exists")
    if not same_password(data, user):
        raise HTTPException(401, "The password was changed. Sign in again.")
    return user


def require_roles(*roles: str):
    async def dep(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"Requires one of: {', '.join(roles)}")
        return user

    return dep


# Anyone except the read-only auditor may run moves. Connecting accounts, people and policy stay with owners and admins.
RUNS_MOVES = ("owner", "admin", "operator", "user")
MANAGES = ("owner", "admin")
can_operate = require_roles(*RUNS_MOVES)
can_admin = require_roles(*MANAGES)


def public(doc: dict) -> dict:
    """Shape a stored document for an API response."""
    out = {k: v for k, v in doc.items() if k not in ("_id", "password", "code_hash", "google_sub", "known_places", "password_version")}
    out["id"] = doc["_id"]
    return out
