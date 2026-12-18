from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

from .. import audit, oauth
from ..config import settings
from ..db import get_db
from ..security import can_admin

router = APIRouter(tags=["connections"])


class StartIn(BaseModel):
    provider: Literal["google_drive", "onedrive"]
    # "read" can look and copy out; "full" is also needed to write into this account as a destination.
    access: Literal["read", "full"] = "read"


def _public(c: dict) -> dict:
    return {k: c.get(k) for k in ("_id", "provider", "access", "account", "status", "created_at")}


@router.post("/oauth/start")
async def oauth_start(body: StartIn, user: dict = Depends(can_admin)):
    """Returns the address of the provider's own sign-in page. The app opens it; the person signs in and allows access there."""
    return {"authorize_url": await oauth.start(get_db(), user, body.provider, body.access)}


_PAGE = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Databunk.ai</title><body style='font-family:system-ui;max-width:420px;margin:15vh auto;padding:0 20px'><h2>{title}</h2><p>{text}</p>"


@router.get("/oauth/{provider}/callback")
async def oauth_callback(provider: str, code: str | None = Query(None), state: str | None = Query(None),
                         error: str | None = Query(None)):
    """The provider sends the person back here. Nothing from the address is shown on the page."""
    name = oauth.by_path(provider)
    db = get_db()
    if error or not code or not state:
        if state:
            await db.oauth_states.delete_one({"_id": state})
        return HTMLResponse(_PAGE.format(title="Not connected", text="Access was not given. You can close this tab and try again."), 400)
    try:
        conn = await oauth.finish(db, state, code)
    except HTTPException as e:
        return HTMLResponse(_PAGE.format(title="Not connected", text=str(e.detail)), e.status_code)
    await audit.record(db, conn["org_id"], conn["user_id"], "cloud_connected", conn["_id"],
                       {"provider": name, "access": conn["access"], "account": conn["account"]})
    if settings.app_return_url:
        return RedirectResponse(f"{settings.app_return_url}{'&' if '?' in settings.app_return_url else '?'}connected={name}")
    return HTMLResponse(_PAGE.format(title="Connected", text="You can close this tab and return to Databunk."))


@router.get("/connections")
async def list_connections(user: dict = Depends(can_admin)):
    return [_public(c) async for c in get_db().cloud_connections.find({"org_id": user["org_id"]}).sort("created_at", -1)]


@router.delete("/connections/{conn_id}")
async def disconnect(conn_id: str, user: dict = Depends(can_admin)):
    db = get_db()
    conn = await db.cloud_connections.find_one({"_id": conn_id, "org_id": user["org_id"]})
    if not conn:
        raise HTTPException(404, "Connection not found")
    await oauth.revoke(conn)
    await db.cloud_connections.delete_one({"_id": conn_id})
    await audit.record(db, user["org_id"], user["_id"], "cloud_disconnected", conn_id, {"provider": conn["provider"]})
    return {"disconnected": True}
