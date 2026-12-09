import hashlib
from types import SimpleNamespace

import httpx
import pytest_asyncio
from mongomock_motor import AsyncMongoMockClient

from app import db as dbmod
from app.main import app
from app.routers import assistant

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
    database = AsyncMongoMockClient()["test"]
    dbmod.state.db = database
    await dbmod.ensure_indexes(database)
    assistant.client_factory = lambda: None
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.database = database
        yield c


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
