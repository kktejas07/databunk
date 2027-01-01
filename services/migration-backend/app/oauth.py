"""Sign-in to Google Drive and OneDrive (OAuth 2.0, authorization-code flow, done on the server).

What is stored: one long-lived REFRESH token per connection, encrypted with TOKEN_ENC_KEY (Fernet). Short-lived access tokens
are fetched when needed and kept only in memory. The client secret and the key live in the server environment.
A person can disconnect at any time; that deletes the stored token and asks the provider to revoke it.
"""
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .cloudcopy import ProviderError
from .config import settings
from .security import new_id, now

PROVIDERS = {
    "google_drive": {
        "label": "Google Drive",
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "revoke_url": "https://oauth2.googleapis.com/revoke",
        "scopes": {"read": ["https://www.googleapis.com/auth/drive.readonly"],
                   "full": ["https://www.googleapis.com/auth/drive"]},
        "extra": {"access_type": "offline", "prompt": "consent"},
        "id": lambda: settings.google_client_id, "secret": lambda: settings.google_client_secret,
        "path": "google",
    },
    "onedrive": {
        "label": "OneDrive",
        "auth_url": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "token_url": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "revoke_url": None,
        "scopes": {"read": ["Files.Read.All", "offline_access"], "full": ["Files.ReadWrite.All", "offline_access"]},
        "extra": {"prompt": "select_account"},
        "id": lambda: settings.microsoft_client_id, "secret": lambda: settings.microsoft_client_secret,
        "path": "microsoft",
    },
    "dropbox": {
        "label": "Dropbox",
        "auth_url": "https://www.dropbox.com/oauth2/authorize",
        "token_url": "https://api.dropboxapi.com/oauth2/token",
        "revoke_url": None,                      # Dropbox revokes with the access token in a header; see revoke()
        "scopes": {"read": ["files.metadata.read", "files.content.read", "account_info.read"],
                   "full": ["files.metadata.read", "files.content.read", "files.content.write", "account_info.read"]},
        "extra": {"token_access_type": "offline"},
        "id": lambda: settings.dropbox_client_id, "secret": lambda: settings.dropbox_client_secret,
        "path": "dropbox",
    },
}
STATE_MINUTES = 10

# Tests replace this to talk to a simulated provider.
http_client = lambda: httpx.AsyncClient(timeout=30)   # noqa: E731


def by_path(path: str) -> str:
    for name, p in PROVIDERS.items():
        if p["path"] == path:
            return name
    raise HTTPException(404, "Unknown provider")


def _fernet() -> Fernet:
    if not settings.token_enc_key:
        raise HTTPException(503, "Cloud sign-in is not set up on this server (TOKEN_ENC_KEY is missing)")
    try:
        return Fernet(settings.token_enc_key.encode())
    except ValueError:
        raise HTTPException(503, "TOKEN_ENC_KEY is not a valid Fernet key")


def seal(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def unseal(blob: str) -> str:
    try:
        return _fernet().decrypt(blob.encode()).decode()
    except InvalidToken:
        raise HTTPException(409, "Stored sign-in cannot be read with the current key. Reconnect the account.")


def redirect_uri(provider: str) -> str:
    return f"{settings.oauth_redirect_base}/api/oauth/{PROVIDERS[provider]['path']}/callback"


def _config(provider: str) -> dict:
    cfg = PROVIDERS[provider]
    if not (cfg["id"]() and cfg["secret"]() and settings.oauth_redirect_base):
        raise HTTPException(503, f"{cfg['label']} sign-in is not set up on this server")
    return cfg


TICKET_SECONDS = 120
EXPIRED = "This sign-in link expired. Start again from the app."


async def start(db, user: dict, provider: str, access: str, return_to: str, nonce: str) -> str:
    cfg = _config(provider)
    _fernet()                                           # fail early if the key is missing
    state = secrets.token_urlsafe(32)
    await db.oauth_states.insert_one({"_id": state, "user_id": user["_id"], "org_id": user["org_id"], "provider": provider,
                                      "access": access, "return_to": return_to, "nonce": nonce, "created": datetime.now(timezone.utc),
                                      "expires_at": (now() + timedelta(minutes=STATE_MINUTES)).isoformat()})
    params = {"client_id": cfg["id"](), "redirect_uri": redirect_uri(provider), "response_type": "code",
              "scope": " ".join(cfg["scopes"][access]), "state": state, **cfg["extra"]}
    return f"{cfg['auth_url']}?{urlencode(params)}"


async def _token_call(provider: str, data: dict) -> dict:
    cfg = _config(provider)
    try:
        async with http_client() as c:
            r = await c.post(cfg["token_url"], data={**data, "client_id": cfg["id"](), "client_secret": cfg["secret"]()})
    except httpx.HTTPError:
        raise ProviderError("sign-in service not reached") from None
    if r.status_code == 429 or r.status_code >= 500:
        raise ProviderError("sign-in service has a problem")    # says nothing about this account, so it must not be marked as signed out
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200:
        return {"error": body.get("error", f"http_{r.status_code}")}
    return body


async def _who(provider: str, access_token: str) -> str | None:
    """Account email, for display only. Best effort."""
    h = {"Authorization": f"Bearer {access_token}"}
    try:
        async with http_client() as c:
            if provider == "dropbox":
                return (await c.post("https://api.dropboxapi.com/2/users/get_current_account", headers=h)).json().get("email")
            url = ("https://www.googleapis.com/drive/v3/about?fields=user(emailAddress)" if provider == "google_drive"
                   else "https://graph.microsoft.com/v1.0/me?$select=userPrincipalName")
            j = (await c.get(url, headers=h)).json()
        return (j.get("user") or {}).get("emailAddress") or j.get("userPrincipalName")
    except Exception:
        return None


async def hold(db, st: dict, code: str) -> str:
    """The provider's redirect connects nothing by itself. It keeps the provider's answer for two
    minutes and gives that browser a new one-time code. Only the person who started, in the browser they started in, can use it."""
    ticket = secrets.token_urlsafe(32)
    await db.oauth_states.insert_one({**{k: st[k] for k in ("user_id", "org_id", "provider", "access", "nonce")}, "_id": ticket,
                                      "purpose": "connect", "code": seal(code), "created": datetime.now(timezone.utc),
                                      "expires_at": (now() + timedelta(seconds=TICKET_SECONDS)).isoformat()})
    return ticket


async def finish(db, user: dict, ticket: str, nonce: str) -> dict:
    """Called by the app, signed in, after the provider's redirect brought the person back to it."""
    st = await db.oauth_states.find_one_and_delete({"_id": ticket, "purpose": "connect"})
    if not st or st["expires_at"] < now().isoformat():
        raise HTTPException(400, EXPIRED)
    if st["user_id"] != user["_id"] or st["org_id"] != user["org_id"] or not secrets.compare_digest(st["nonce"].encode(), nonce.encode()):
        raise HTTPException(403, "This was started by someone else or in another browser, so nothing was connected.")
    code = unseal(st["code"])
    tok = await _token_call(st["provider"], {"grant_type": "authorization_code", "code": code,
                                             "redirect_uri": redirect_uri(st["provider"])})
    if "error" in tok or not tok.get("access_token"):
        raise HTTPException(400, "The provider did not accept the sign-in.")
    if not tok.get("refresh_token"):
        raise HTTPException(400, "The provider gave no long-lived access. Remove Databunk from your account's connected apps and try again.")
    if st["provider"] == "google_drive" and "scope" in tok:
        # Google lets people untick single permissions and still signs them in. Without Drive access nothing here can work.
        granted = set(tok["scope"].split())
        full = PROVIDERS["google_drive"]["scopes"]["full"][0]
        if full not in granted and not (st["access"] == "read" and PROVIDERS["google_drive"]["scopes"]["read"][0] in granted):
            raise HTTPException(400, "Google Drive access was not ticked on Google's page. Connect again and tick the Google Drive box.")
    conn = {"_id": new_id(), "org_id": st["org_id"], "user_id": st["user_id"], "provider": st["provider"],
            "access": st["access"], "account": await _who(st["provider"], tok["access_token"]),
            "refresh_token": seal(tok["refresh_token"]), "status": "connected", "created_at": now().isoformat(),
            "signed_in_at": now().isoformat()}
    # Signing in again to the same account renews that connection, so a move that stopped when the sign-in expired can be continued.
    # (Google ends every sign-in after 7 days while the project is in Testing.)
    old = conn["account"] and await db.cloud_connections.find_one_and_update(
        {"org_id": conn["org_id"], "provider": conn["provider"], "access": conn["access"], "account": conn["account"]},
        {"$set": {k: conn[k] for k in ("refresh_token", "status", "user_id", "signed_in_at")}})
    if old:
        return {**conn, "_id": old["_id"]}
    await db.cloud_connections.insert_one(conn)
    return conn


async def access_token(db, conn: dict) -> str:
    """A fresh short-lived access token, never stored."""
    tok = await _token_call(conn["provider"], {"grant_type": "refresh_token", "refresh_token": unseal(conn["refresh_token"])})
    if "error" in tok or not tok.get("access_token"):
        await db.cloud_connections.update_one({"_id": conn["_id"]}, {"$set": {"status": "needs_reconnect"}})
        raise HTTPException(409, "The cloud account needs to be connected again.")
    if tok.get("refresh_token"):        # Microsoft rotates refresh tokens
        await db.cloud_connections.update_one({"_id": conn["_id"]}, {"$set": {"refresh_token": seal(tok["refresh_token"])}})
    return tok["access_token"]


async def revoke(conn: dict) -> bool:
    """Ends the access at the provider. False when a provider that supports this did not confirm it; we still delete our copy."""
    if conn.get("kind", "oauth") != "oauth":
        return True
    cfg = PROVIDERS[conn["provider"]]
    try:
        if conn["provider"] == "dropbox":
            tok = await _token_call("dropbox", {"grant_type": "refresh_token", "refresh_token": unseal(conn["refresh_token"])})
            async with http_client() as c:
                r = await c.post("https://api.dropboxapi.com/2/auth/token/revoke", headers={"Authorization": f"Bearer {tok['access_token']}"})
        elif cfg["revoke_url"]:
            async with http_client() as c:
                r = await c.post(cfg["revoke_url"], data={"token": unseal(conn["refresh_token"])})
        else:
            return True
        return r.status_code in (200, 400)          # 400: Google no longer knows this token, so the access has already ended
    except Exception:
        return False
