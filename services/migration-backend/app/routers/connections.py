from typing import Literal

import asyncio
import json
import re
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from .. import audit, cloudauth, cloudcopy, netguard, oauth
from .. import connectors  # noqa: F401  (registers the built-in connectors)
from ..config import settings
from ..db import get_db
from ..security import can_admin, can_operate, new_id, now

router = APIRouter(tags=["connections"])


class StartIn(BaseModel):
    provider: Literal["google_drive", "onedrive", "dropbox"]
    # "read" can look and copy out; "full" is also needed to write into this account as a destination.
    access: Literal["read", "full"] = "read"
    return_to: str | None = Field(None, max_length=300)       # where the app wants the person back: one of APP_RETURN_URLS, exactly


def _public(c: dict) -> dict:
    return {k: c.get(k) for k in ("_id", "provider", "kind", "access", "account", "status", "created_at")} | {"kind": c.get("kind", "oauth")}


@router.post("/oauth/start")
async def oauth_start(body: StartIn, user: dict = Depends(can_admin)):
    """Returns the address of the provider's own sign-in page. The app opens it; the person signs in and allows access there."""
    if body.return_to and body.return_to not in settings.app_return_urls:
        raise HTTPException(400, "That return address is not allowed")
    return {"authorize_url": await oauth.start(get_db(), user, body.provider, body.access, body.return_to)}


_PAGE = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Databunk.ai</title><body style='font-family:system-ui;max-width:420px;margin:15vh auto;padding:0 20px'><h2>{title}</h2><p>{text}</p>"


@router.get("/oauth/{provider}/callback")
async def oauth_callback(provider: str, code: str | None = Query(None), state: str | None = Query(None),
                         error: str | None = Query(None)):
    """The provider sends the person back here. Nothing from the address is shown on the page.
    The app is told what happened with a short word (`connected` or `connect_error`), never with text."""
    name = oauth.by_path(provider)
    db = get_db()
    st = await db.oauth_states.find_one({"_id": state, "purpose": {"$exists": False}}) if state else None
    back = (st or {}).get("return_to") or settings.app_return_url

    def done(params: dict, title: str, text: str, status: int = 200):
        if back:
            return RedirectResponse(f"{back}{'&' if '?' in back else '?'}{urlencode(params)}", status_code=302)
        return HTMLResponse(_PAGE.format(title=title, text=text), status)

    if error or not code or not st:
        if st:
            await db.oauth_states.delete_one({"_id": state})
        if not st and not error:
            return done({"connect_error": "expired"}, "Not connected", oauth.EXPIRED, 400)
        return done({"connect_error": "denied"}, "Not connected", "Access was not given. You can close this tab and try again.", 400)
    try:
        conn = await oauth.finish(db, state, code)
    except HTTPException as e:
        return done({"connect_error": getattr(e, "code", "failed")}, "Not connected", str(e.detail), e.status_code)
    await audit.record(db, conn["org_id"], conn["user_id"], "cloud_connected", conn["_id"],
                       {"provider": name, "access": conn["access"], "account": conn["account"]})
    return done({"connected": name}, "Connected", "You can close this tab and return to Databunk.")


@router.get("/connections")
async def list_connections(user: dict = Depends(can_operate)):
    return [_public(c) async for c in get_db().cloud_connections.find({"org_id": user["org_id"]}).sort("created_at", -1)]


@router.delete("/connections/{conn_id}")
async def disconnect(conn_id: str, user: dict = Depends(can_admin)):
    db = get_db()
    conn = await db.cloud_connections.find_one({"_id": conn_id, "org_id": user["org_id"]})
    if not conn:
        raise HTTPException(404, "Connection not found")
    revoked = await oauth.revoke(conn)
    await db.cloud_connections.delete_one({"_id": conn_id})
    await audit.record(db, user["org_id"], user["_id"], "cloud_disconnected", conn_id, {"provider": conn["provider"], "revoked": revoked})
    return {"disconnected": True, "revoked": revoked}


# ---------------------------------------------------------------- catalog

@router.get("/providers")
async def providers(user: dict = Depends(can_admin)):
    """What the Connect screen can offer. 'available' is false when this server is not set up for it (the note says what is missing)."""
    def oauth_item(pid, label, note):
        cfg = oauth.PROVIDERS[pid]
        ok = bool(cfg["id"]() and cfg["secret"]())
        return {"id": pid, "label": label, "kind": "oauth", "available": ok, "note": note if ok else "Not set up on this server yet"}
    return [
        oauth_item("google_drive", "Google Drive", "Sign in with Google and allow or deny"),
        oauth_item("onedrive", "OneDrive", "Sign in with Microsoft and allow or deny"),
        oauth_item("dropbox", "Dropbox", "Sign in with Dropbox and allow or deny"),
        {"id": "s3", "label": "Amazon S3", "kind": "aws_role", "available": bool(settings.aws_account_id),
         "note": "Create a role in your AWS account with one click. No keys are shared." if settings.aws_account_id else "Not set up on this server yet"},
        {"id": "sftp", "label": "SFTP server", "kind": "password", "available": True, "note": "Address and login"},
        {"id": "webdav", "label": "WebDAV / Nextcloud", "kind": "password", "available": True, "note": "Address and login"},
        {"id": "icloud", "label": "iCloud Drive", "kind": "device", "available": False,
         "note": "Apple gives no sign-in for this. It will be read from your own phone or Mac by the Databunk app (coming)."},
    ]


# ---------------------------------------------------------------- AWS S3 via a role in the customer's account

class S3Start(BaseModel):
    bucket: str = Field(min_length=3, max_length=63)
    prefix: str = Field("", max_length=512)
    region: str = Field("us-east-1", max_length=30)
    access: Literal["read", "full"] = "read"


class S3Verify(BaseModel):
    role_arn: str = Field(max_length=2048)


def role_template(account_id: str, external_id: str, bucket: str, prefix: str, access: str) -> str:
    """CloudFormation for a role that only this server's account can assume, only with this external ID, only on this bucket."""
    resource = f"arn:aws:s3:::{bucket}/{prefix.strip('/') + '/' if prefix.strip('/') else ''}*"
    actions = ["s3:GetObject"] + (["s3:PutObject", "s3:AbortMultipartUpload"] if access == "full" else [])
    stmts = [f"""        - Effect: Allow
          Action: [{', '.join(actions)}]
          Resource: {resource}""",
             f"""        - Effect: Allow
          Action: [s3:ListBucket{', s3:ListBucketMultipartUploads' if access == 'full' else ''}]
          Resource: arn:aws:s3:::{bucket}"""]
    return f"""AWSTemplateFormatVersion: '2010-09-09'
Description: Lets Databunk.ai {'read from and write to' if access == 'full' else 'read from'} one S3 bucket. Delete this stack to remove all access.
Resources:
  DatabunkRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: DatabunkAccess-{external_id[:8]}
      MaxSessionDuration: 3600
      AssumeRolePolicyDocument:
        Version: '2012-10-17'
        Statement:
          - Effect: Allow
            Principal: {{AWS: 'arn:aws:iam::{account_id}:root'}}
            Action: sts:AssumeRole
            Condition:
              StringEquals: {{'sts:ExternalId': '{external_id}'}}
      Policies:
        - PolicyName: DatabunkBucketAccess
          PolicyDocument:
            Version: '2012-10-17'
            Statement:
{chr(10).join(stmts)}
Outputs:
  RoleArn:
    Value: !GetAtt DatabunkRole.Arn
"""


@router.post("/connections/s3/start")
async def s3_start(body: S3Start, user: dict = Depends(can_admin)):
    if not settings.aws_account_id:
        raise HTTPException(503, "Amazon S3 is not set up on this server (AWS_ACCOUNT_ID is missing)")
    if not cloudauth.BUCKET_RE.match(body.bucket) or ".." in body.bucket:
        raise HTTPException(400, "That bucket name is not valid")
    if not re.fullmatch(r"[\w./ -]*", body.prefix) or ".." in body.prefix:
        raise HTTPException(400, "That folder is not valid")
    ext = secrets.token_urlsafe(24)
    doc = {"_id": new_id(), "org_id": user["org_id"], "user_id": user["_id"], "provider": "s3", "kind": "aws_role",
           "access": body.access, "bucket": body.bucket, "prefix": body.prefix.strip("/"), "region": body.region,
           "external_id": ext, "role_arn": None, "account": body.bucket, "status": "pending", "created_at": now()}
    await get_db().cloud_connections.insert_one(doc)
    return {"connection_id": doc["_id"], "template": role_template(settings.aws_account_id, ext, body.bucket, body.prefix, body.access),
            "next": "Create a CloudFormation stack from this template in your AWS account, then send the RoleArn it shows to /connections/s3/{id}/verify."}


@router.post("/connections/s3/{conn_id}/verify")
async def s3_verify(conn_id: str, body: S3Verify, user: dict = Depends(can_admin)):
    db = get_db()
    conn = await db.cloud_connections.find_one({"_id": conn_id, "org_id": user["org_id"], "kind": "aws_role"})
    if not conn:
        raise HTTPException(404, "Connection not found")
    if not cloudauth.ROLE_RE.match(body.role_arn):
        raise HTTPException(400, "That does not look like a role ARN (arn:aws:iam::123456789012:role/...)")
    creds = await asyncio.to_thread(cloudauth.assume_role, body.role_arn, conn["external_id"], conn["region"])
    from ..connectors.s3 import S3
    probe = S3(json.dumps({**creds, "bucket": conn["bucket"], "prefix": conn["prefix"]}))
    try:
        async for _ in probe.list_files():
            break
    except Exception:
        raise HTTPException(409, "The role was accepted but the bucket could not be listed. Check the bucket name, region and the role's permissions.")
    await db.cloud_connections.update_one({"_id": conn_id}, {"$set": {"role_arn": body.role_arn, "status": "connected"}})
    await audit.record(db, user["org_id"], user["_id"], "cloud_connected", conn_id,
                       {"provider": "s3", "access": conn["access"], "account": conn["bucket"]})
    return _public({**conn, "status": "connected"})


# ---------------------------------------------------------------- servers with an address and a login (SFTP, WebDAV)

class ServerIn(BaseModel):
    provider: Literal["sftp", "webdav"]
    access: Literal["read", "full"] = "read"
    host: str | None = Field(None, max_length=253)          # sftp
    port: int = Field(22, ge=1, le=65535)
    url: str | None = Field(None, max_length=2048)          # webdav
    username: str = Field(min_length=1, max_length=256)
    password: str | None = Field(None, max_length=4096)
    private_key: str | None = Field(None, max_length=16384)
    passphrase: str | None = Field(None, max_length=1024)
    base_path: str = Field("", max_length=1024)


@router.post("/connections/server")
async def server_connect(body: ServerIn, user: dict = Depends(can_admin)):
    """Checks the login really works, then stores it sealed. The password is never returned or logged."""
    from urllib.parse import urlparse
    db = get_db()
    if body.provider == "sftp":
        if not body.host or not (body.password or body.private_key):
            raise HTTPException(400, "SFTP needs an address and a password or key")
        await netguard.check_host(body.host, body.port)
        secret = {"host": body.host, "port": body.port, "username": body.username, "password": body.password,
                  "private_key": body.private_key, "passphrase": body.passphrase}
        host_key, label = await _pin_sftp_key(secret), f"{body.username}@{body.host}"
    else:
        u = urlparse(body.url or "")
        if u.scheme != "https" and not settings.allow_private_hosts:
            raise HTTPException(400, "WebDAV needs an https:// address")
        if u.scheme not in ("http", "https") or not u.hostname:
            raise HTTPException(400, "That WebDAV address is not valid")
        if not body.password:
            raise HTTPException(400, "WebDAV needs a password")
        await netguard.check_host(u.hostname, u.port or (443 if u.scheme == "https" else 80))
        secret, host_key, label = {"url": body.url, "username": body.username, "password": body.password}, None, f"{body.username}@{u.hostname}"
    conn = {"_id": new_id(), "org_id": user["org_id"], "user_id": user["_id"], "provider": body.provider, "kind": "password",
            "access": body.access, "account": label, "status": "connected", "created_at": now(),
            "secret": oauth.seal(json.dumps(secret)), "host_key": host_key, "base_path": body.base_path.strip("/")}
    # Prove it works before saving.
    try:
        probe = cloudcopy.make_provider(body.provider, await cloudauth.credential(db, conn))
        try:
            async for _ in probe.list_files():
                break
        finally:
            await probe.aclose()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(409, "Could not sign in with those details. Check the address, login and folder.")
    await db.cloud_connections.insert_one(conn)
    await audit.record(db, user["org_id"], user["_id"], "cloud_connected", conn["_id"],
                       {"provider": body.provider, "access": body.access, "account": label})
    return _public(conn)


async def _pin_sftp_key(secret: dict) -> str:
    """Trust on first use: remember the server's key now, refuse any different key later."""
    import asyncssh
    from ..connectors.sftp import connect_args
    kw = connect_args({**secret, "host_key": None})
    try:
        conn = await asyncssh.connect(**kw)
    except (OSError, asyncssh.Error):
        raise HTTPException(409, "Could not sign in with those details. Check the address and login.")
    try:
        return conn.get_server_host_key().export_public_key().decode().strip()
    finally:
        conn.close()
