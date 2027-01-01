"""Sign in to Databunk with Google. This is only about WHO the person is (name and email); it never touches their Drive.

Drive access is a separate, later step (routers/connections.py) with its own permission.

Rules:
- Invite-only: the email must already belong to a user an admin added. Nothing here creates a workspace or a user.
- The email must be verified by Google. The Google account id is saved on first use and must match afterwards.
- The app gets a one-time code, not tokens in an address. It trades the code for tokens together with a secret nonce only that
  app instance knows, so a code planted by someone else is useless.
"""
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from .. import audit, oauth
from ..config import settings
from ..db import get_db
from ..security import now
from .auth import issue_tokens

router = APIRouter(tags=["sign-in"])
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
STATE_MINUTES, CODE_SECONDS = 10, 120

_PAGE = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Databunk.ai</title><body style='font-family:system-ui;max-width:420px;margin:15vh auto;padding:0 20px'><h2>{title}</h2><p>{text}</p>"


def _redirect_uri() -> str:
    return f"{settings.oauth_redirect_base}/api/auth/google/callback"


class StartIn(BaseModel):
    return_to: str = Field(max_length=300)
    nonce: str = Field(min_length=32, max_length=200)


class ExchangeIn(BaseModel):
    code: str = Field(min_length=10, max_length=200)
    nonce: str = Field(min_length=32, max_length=200)


def _allowed(url: str) -> bool:
    return url in settings.app_return_urls


@router.post("/auth/google/start")
async def google_start(body: StartIn):
    if not (settings.google_client_id and settings.google_client_secret and settings.oauth_redirect_base):
        raise HTTPException(503, "Google sign-in is not set up on this server")
    if not _allowed(body.return_to):
        raise HTTPException(400, "That return address is not allowed")
    state = secrets.token_urlsafe(32)
    await get_db().oauth_states.insert_one({"_id": state, "purpose": "login", "nonce": body.nonce, "return_to": body.return_to,
                                            "created": datetime.now(timezone.utc), "expires_at": (now() + timedelta(minutes=STATE_MINUTES)).isoformat()})
    q = {"client_id": settings.google_client_id, "redirect_uri": _redirect_uri(), "response_type": "code",
         "scope": "openid email", "state": state, "prompt": "select_account"}
    return {"authorize_url": f"{AUTH_URL}?{urlencode(q)}"}


def _back(return_to: str, **params) -> RedirectResponse:
    return RedirectResponse(f"{return_to}{'&' if '?' in return_to else '?'}{urlencode(params)}", status_code=302)


@router.get("/auth/google/callback")
async def google_callback(code: str | None = Query(None), state: str | None = Query(None), error: str | None = Query(None)):
    db = get_db()
    st = await db.oauth_states.find_one_and_delete({"_id": state, "purpose": "login"}) if state else None
    if not st or st["expires_at"] < now().isoformat():
        return HTMLResponse(_PAGE.format(title="Sign-in expired", text="Start again from the app."), 400)
    if error or not code:
        return _back(st["return_to"], sign_in="cancelled")
    try:
        async with oauth.http_client() as c:
            tok = await c.post("https://oauth2.googleapis.com/token", data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(),
                "client_id": settings.google_client_id, "client_secret": settings.google_client_secret})
            if tok.status_code != 200 or "access_token" not in tok.json():
                return _back(st["return_to"], sign_in="failed")
            info = await c.get(USERINFO_URL, headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
    except httpx.HTTPError:
        return _back(st["return_to"], sign_in="failed")
    if info.status_code != 200:
        return _back(st["return_to"], sign_in="failed")
    p = info.json()
    email, sub = (p.get("email") or "").lower(), p.get("sub")
    if not (email and sub) or p.get("email_verified") is not True:
        return _back(st["return_to"], sign_in="unverified")
    user = await db.users.find_one({"email": email})
    if not user:
        return _back(st["return_to"], sign_in="no_account")          # invite-only: ask an admin to add this email
    if user.get("google_sub") and user["google_sub"] != sub:
        await audit.record(db, user["org_id"], user["_id"], "sign_in_refused", detail={"method": "google", "reason": "different Google account"})
        return _back(st["return_to"], sign_in="failed")
    if not user.get("google_sub"):
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"google_sub": sub}})
    code_out = secrets.token_urlsafe(32)
    await db.login_codes.insert_one({"_id": code_out, "user_id": user["_id"], "nonce": st["nonce"],
                                     "created": datetime.now(timezone.utc), "expires_at": (now() + timedelta(seconds=CODE_SECONDS)).isoformat()})
    return _back(st["return_to"], login_code=code_out)


@router.post("/auth/exchange")
async def exchange(body: ExchangeIn):
    """Trade the one-time code (and the app's own nonce) for tokens."""
    db = get_db()
    doc = await db.login_codes.find_one_and_delete({"_id": body.code})
    if not doc or doc["expires_at"] < now().isoformat() or not secrets.compare_digest(doc["nonce"], body.nonce):
        raise HTTPException(401, "This sign-in code is not valid. Try again.")
    user = await db.users.find_one({"_id": doc["user_id"]})
    if not user:
        raise HTTPException(401, "Account no longer exists")
    await audit.record(db, user["org_id"], user["_id"], "sign_in", detail={"method": "google"})
    return await issue_tokens(db, user)
