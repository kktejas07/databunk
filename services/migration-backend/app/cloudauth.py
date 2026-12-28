"""Turns any saved connection into the credential string its connector needs, fresh each time and never stored in that form.

  oauth       -> a short-lived access token (Google Drive, OneDrive, Dropbox)
  aws_role    -> JSON with temporary AWS credentials from STS AssumeRole (the customer's role, our external ID)
  password    -> JSON with the sealed login details (SFTP, WebDAV), decrypted only in memory for this run
Connectors receive this single string, so the copier and the routes stay the same for every kind of cloud.
"""
import asyncio
import json
import re

from fastapi import HTTPException

from . import oauth
from .config import settings

ROLE_RE = re.compile(r"^arn:aws:iam::\d{12}:role/[\w+=,.@/-]{1,512}$")
BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def assume_role(role_arn: str, external_id: str, region: str) -> dict:
    """Blocking STS call. Returns temporary credentials that expire in an hour."""
    import boto3
    from botocore.exceptions import ClientError
    try:
        r = boto3.client("sts", region_name=settings.aws_region).assume_role(
            RoleArn=role_arn, ExternalId=external_id, RoleSessionName="databunk", DurationSeconds=3600)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        raise HTTPException(409, "AWS refused the role. Check the role ARN, and that the stack finished and trusts this server's account."
                            if code == "AccessDenied" else f"AWS could not assume the role ({code or 'error'}).")
    c = r["Credentials"]
    return {"access_key": c["AccessKeyId"], "secret_key": c["SecretAccessKey"], "token": c["SessionToken"], "region": region}


def renewer(db, conn: dict):
    """For a run that outlives one access token. Reads the connection again, because Microsoft replaces the refresh token each time."""
    if conn.get("kind", "oauth") != "oauth":
        return None

    async def renew() -> str:
        current = await db.cloud_connections.find_one({"_id": conn["_id"], "org_id": conn["org_id"]})
        if not current:
            raise HTTPException(409, "A connected account was removed, so the copy stopped. Reconnect it and continue.")
        return await credential(db, current)
    return renew


async def credential(db, conn: dict) -> str:
    kind = conn.get("kind", "oauth")
    if kind != "oauth" and conn.get("status") != "connected":
        raise HTTPException(409, "This connection's setup is not finished. Finish it, or disconnect it and start again.")
    if kind == "oauth":
        return await oauth.access_token(db, conn)
    if kind == "aws_role":
        creds = await asyncio.to_thread(assume_role, conn["role_arn"], conn["external_id"], conn["region"])
        return json.dumps({**creds, "bucket": conn["bucket"], "prefix": conn.get("prefix", "")})
    if kind == "password":
        data = json.loads(oauth.unseal(conn["secret"]))
        return json.dumps({**data, "host_key": conn.get("host_key"), "base_path": conn.get("base_path", "")})
    raise HTTPException(409, "Unknown connection type")
