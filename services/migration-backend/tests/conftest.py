import hashlib
import os
from types import SimpleNamespace

import httpx
import pytest_asyncio
from mongomock_motor import AsyncMongoMockClient
from motor.motor_asyncio import AsyncIOMotorClient

from app import db as dbmod
from app.main import app
from app.routers import assistant
from app.security import new_id

# Set this to a throwaway MongoDB to run the same tests on the real thing. Each test gets its own database, dropped afterwards.
REAL_MONGO = os.getenv("TEST_MONGO_URL")
MB = 1024 * 1024


def _bulk_write(self, requests, ordered=True, **kwargs):
    """mongomock's bulk_write passes an argument the installed pymongo rejects.
    Real MongoDB handles bulk_write natively; this only applies the updates one by one in tests."""
    for r in requests:
        self.update_one(r._filter, r._doc, upsert=bool(r._upsert))


import mongomock.collection as _mc  # noqa: E402

_mc.Collection.bulk_write = _bulk_write


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest_asyncio.fixture
async def client():
    real = AsyncIOMotorClient(REAL_MONGO) if REAL_MONGO else None
    database = real[f"databunk_test_{new_id()}"] if real else AsyncMongoMockClient()["test"]
    dbmod.state.db = database
    await dbmod.ensure_indexes(database)
    assistant.client_factory = lambda: None
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.database = database
        try:
            yield c
        finally:
            if real:
                await real.drop_database(database.name)
                real.close()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def register(client, email="owner@acme.test", org="Acme"):
    r = await client.post("/api/auth/register", json={
        "email": email, "password": "correct-horse-battery", "name": "Olive Owner", "org_name": org})
    assert r.status_code == 201, r.text
    return r.json()["access_token"], r.json()["refresh_token"]


async def add_device(client, token, name, platform="android", free=500 * 1024 * MB):
    r = await client.post("/api/devices", headers=auth(token), json={
        "name": name, "platform": platform, "storage_total": 1000 * 1024 * MB, "storage_free": free})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def pair(client, token, source, target):
    r = await client.post("/api/pairings", headers=auth(token), json={"source_device_id": source})
    assert r.status_code == 201, r.text
    r = await client.post("/api/pairings/claim", headers=auth(token),
                          json={"code": r.json()["code"], "target_device_id": target})
    assert r.status_code == 200, r.text


def file_entry(path, size, content=None, **extra):
    return {"path": path, "size": size, "sha256": sha(content or path), **extra}


async def make_job(client, token, source, target, **extra):
    body = {"source_device_id": source, "target_type": "device", "target_device_id": target,
            "transport": "wifi_direct", **extra}
    r = await client.post("/api/jobs", headers=auth(token), json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def upload(client, token, job, files):
    r = await client.post(f"/api/jobs/{job}/manifest", headers=auth(token), json={"files": files, "final": True})
    assert r.status_code == 200, r.text


def fake_model(*steps):
    """A stand-in for the Anthropic client that plays back scripted responses."""
    queue = list(steps)

    async def create(**kwargs):
        return queue.pop(0)

    return SimpleNamespace(messages=SimpleNamespace(create=create))


def tool_use(name, args, id="t1"):
    block = SimpleNamespace(type="tool_use", id=id, name=name, input=args)
    return SimpleNamespace(stop_reason="tool_use", content=[block])


def final_text(text):
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


NONCE = "n" * 48


async def connect_cloud(client, owner, code="good-code", access="read"):
    """Connects a Google Drive the way the app does. Returns the provider's query and the last answer."""
    from urllib.parse import parse_qs, urlparse
    from app.config import settings
    settings.app_return_urls = ["https://app.example.test/", "databunk://auth"]
    r = await client.post("/api/oauth/start", headers=auth(owner), json={
        "provider": "google_drive", "access": access, "return_to": "https://app.example.test/", "nonce": NONCE})
    assert r.status_code == 200, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["authorize_url"]).query).items()}
    cb = await client.get("/api/oauth/google/callback", params={"code": code, "state": q["state"]})
    ticket = cb.headers["location"].split("?connect_code=")[1]
    return q, await client.post("/api/oauth/finish", headers=auth(owner), json={"code": ticket, "nonce": NONCE})
