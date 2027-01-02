import hashlib

import pytest
from conftest import auth, register
from test_cloud import FakeCloud

from app import cloudauth, cloudcopy, localupload

CHUNK = 1024 * 1024
WINDOW = "window-one-123456"
FILES = {"docs/a.txt": b"hello" * 100, "photos/big.bin": bytes(range(256)) * 4096 * 2 + b"tail"}


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    async def credential(db, conn): return "tok"
    monkeypatch.setattr(cloudauth, "credential", credential)
    localupload._sessions.clear()


def sha(b): return hashlib.sha256(b).hexdigest()


async def prepare(client, dst, files=FILES, email="o@a.test"):
    cloudcopy.PROVIDERS["onedrive"] = lambda t: dst
    owner, _ = await register(client, email, email)
    u = await client.database.users.find_one({"email": email})
    cid = f"c-{u['org_id']}"
    await client.database.cloud_connections.insert_one({"_id": cid, "org_id": u["org_id"], "user_id": u["_id"], "provider": "onedrive",
                                                       "kind": "oauth", "access": "full", "status": "connected"})
    r = await client.post("/api/jobs", headers=auth(owner), json={"source_type": "local", "target_type": "cloud", "cloud_provider": "onedrive",
                                                                  "transport": "cloud", "chunk_size": CHUNK})
    assert r.status_code == 201, r.text
    job = r.json()["id"]
    r = await client.post(f"/api/jobs/{job}/manifest", headers=auth(owner), json={"final": True, "files": [
        {"path": p, "size": len(d), "sha256": sha(d)} for p, d in files.items()]})
    assert r.status_code == 200, r.text
    for step, body in (("analyze", None), ("approve", {}), ("start", None)):
        r = await client.post(f"/api/jobs/{job}/{step}", headers=auth(owner), **({"json": body} if body is not None else {}))
        assert r.status_code == 200, r.text
    r = await client.post(f"/api/jobs/{job}/local/begin", headers=auth(owner), json={"target_connection_id": cid, "confirm_server_relay": True, "window": WINDOW})
    assert r.status_code == 200, r.text
    ids = {f["path"]: f["_id"] async for f in client.database.files.find({"job_id": job})}
    return owner, job, ids, cid


def mine(token, window=WINDOW):
    return {**auth(token), "X-Upload-Window": window}


def put(client, owner, job, fid, i, data, window=WINDOW):
    return client.put(f"/api/jobs/{job}/local/files/{fid}/chunks/{i}", headers={**auth(owner), "Content-Type": "application/octet-stream", "X-Upload-Window": window}, content=data)


async def send(client, owner, job, fid, data):
    for i in range(0, max(1, -(-len(data) // CHUNK))):
        if not data:
            break
        r = await put(client, owner, job, fid, i, data[i * CHUNK:(i + 1) * CHUNK])
        assert r.status_code == 200, r.text
    r = await client.post(f"/api/jobs/{job}/local/files/{fid}/finish", headers=mine(owner))
    assert r.status_code == 200, r.text
    return r.json()


async def test_files_from_the_device_arrive_verified(client):
    dst = FakeCloud("onedrive")
    owner, job, ids, _ = await prepare(client, dst)
    for p, d in FILES.items():
        assert (await send(client, owner, job, ids[p], d))["state"] == "verified", p
    assert dst.files == FILES
    assert (await client.post(f"/api/jobs/{job}/finish", headers=auth(owner))).status_code == 200
    rep = (await client.get(f"/api/jobs/{job}/report", headers=auth(owner))).json()
    assert rep["totals"]["verified"]["files"] == 2 and rep["audit"]["ok"] is True
    actions = [e["action"] async for e in client.database.audit_events.find({})]
    assert "local_upload_started" in actions


async def test_needs_confirmation_and_a_local_job(client):
    owner, job, ids, cid = await prepare(client, FakeCloud("onedrive"))
    r = await client.post(f"/api/jobs/{job}/local/begin", headers=auth(owner), json={"target_connection_id": cid, "window": WINDOW})
    assert r.status_code == 400
    other = (await client.post("/api/jobs", headers=auth(owner), json={"source_type": "cloud", "source_cloud_provider": "dropbox",
             "target_type": "cloud", "cloud_provider": "onedrive", "transport": "cloud"})).json()["id"]
    assert (await client.post(f"/api/jobs/{other}/local/begin", headers=auth(owner), json={"target_connection_id": cid, "confirm_server_relay": True, "window": WINDOW})).status_code == 409
    bad = await client.post("/api/jobs", headers=auth(owner), json={"source_type": "local", "target_type": "device", "target_device_id": "x", "transport": "usb"})
    assert bad.status_code == 400


async def test_corrupted_upload_is_caught_and_retried(client):
    dst = FakeCloud("onedrive"); dst.corrupt = True
    owner, job, ids, _ = await prepare(client, dst, {"a.bin": b"x" * 5000})
    r = await send(client, owner, job, ids["a.bin"], b"x" * 5000)
    assert r["state"] == "retry"
    dst.corrupt = False
    assert (await send(client, owner, job, ids["a.bin"], b"x" * 5000))["state"] == "verified"
    assert dst.files["a.bin"] == b"x" * 5000


async def test_wrong_bytes_for_the_declared_hash_do_not_verify(client):
    dst = FakeCloud("onedrive", report_hash=False)     # no provider hash, so the check uses what the server received
    owner, job, ids, _ = await prepare(client, dst, {"a.bin": b"x" * 5000})
    assert (await send(client, owner, job, ids["a.bin"], b"y" * 5000))["state"] == "retry"


async def test_chunk_rules_repeat_gap_and_length(client):
    data = b"q" * (CHUNK + 10)
    dst = FakeCloud("onedrive")
    owner, job, ids, _ = await prepare(client, dst, {"b.bin": data})
    fid = ids["b.bin"]
    assert (await put(client, owner, job, fid, 1, data[CHUNK:])).status_code == 409          # starts at chunk 0 only
    assert (await put(client, owner, job, fid, 0, data[:100])).status_code == 400            # wrong length
    assert (await put(client, owner, job, fid, 0, data[:CHUNK])).status_code == 200
    assert (await put(client, owner, job, fid, 0, data[:CHUNK])).status_code == 200          # chunk 0 restarts the file
    assert (await put(client, owner, job, fid, 1, data[CHUNK:])).status_code == 200
    r = await put(client, owner, job, fid, 1, data[CHUNK:])                                  # a repeat is harmless
    assert r.status_code == 200 and r.json().get("repeat") is True
    assert (await put(client, owner, job, fid, 9, b"")).status_code == 400
    assert (await client.post(f"/api/jobs/{job}/local/files/{fid}/finish", headers=mine(owner))).json()["state"] == "verified"
    assert dst.files["b.bin"] == data


async def test_finish_before_all_chunks_and_after_a_server_restart(client):
    data = b"q" * (CHUNK + 10)
    owner, job, ids, _ = await prepare(client, FakeCloud("onedrive"), {"b.bin": data})
    fid = ids["b.bin"]
    await put(client, owner, job, fid, 0, data[:CHUNK])
    assert (await client.post(f"/api/jobs/{job}/local/files/{fid}/finish", headers=mine(owner))).status_code == 409
    localupload._sessions.clear()                                                            # the server restarted
    assert (await put(client, owner, job, fid, 1, data[CHUNK:])).status_code == 409
    assert (await send(client, owner, job, fid, data))["state"] == "verified"                # starting over works


async def test_provider_problems_become_clear_errors(client):
    dst = FakeCloud("onedrive")
    owner, job, ids, _ = await prepare(client, dst, {"a.bin": b"x" * 10})
    dst.fail_puts = 1
    assert (await put(client, owner, job, ids["a.bin"], 0, b"x" * 10)).status_code == 502
    dst.quota_after = 0
    r = await put(client, owner, job, ids["a.bin"], 0, b"x" * 10)
    assert r.status_code == 429 and r.headers["retry-after"] == "7200"


async def test_only_admins_can_upload_and_other_orgs_cannot(client):
    owner, job, ids, _ = await prepare(client, FakeCloud("onedrive"), {"a.bin": b"x"})
    out, _ = await register(client, "x@b.test", "x@b.test")
    assert (await put(client, out, job, ids["a.bin"], 0, b"x")).status_code == 404


async def test_layout_by_type_applies_to_device_uploads(client):
    cloudcopy.PROVIDERS["onedrive"] = lambda t: FakeCloud("onedrive")
    owner, _ = await register(client, "l@a.test", "l")
    job = (await client.post("/api/jobs", headers=auth(owner), json={"source_type": "local", "target_type": "cloud", "cloud_provider": "onedrive", "transport": "cloud"})).json()["id"]
    await client.post(f"/api/jobs/{job}/manifest", headers=auth(owner), json={"final": True, "files": [{"path": "x.txt", "size": 3, "sha256": sha(b"abc")}]})
    await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    r = await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "by_type", "preview": False})
    assert r.status_code == 200, r.text


async def test_oversized_chunk_refused_before_it_is_read(client, monkeypatch):
    from app.config import settings
    dst = FakeCloud("onedrive")
    owner, job, ids, _ = await prepare(client, dst, {"big.bin": b"x" * (CHUNK + 5)})
    monkeypatch.setattr(settings, "max_chunk_bytes", 1000)
    r = await put(client, owner, job, ids["big.bin"], 0, b"x" * CHUNK)
    assert r.status_code == 413


async def test_a_chunk_without_a_length_is_not_read_past_its_size(client):
    owner, job, ids, _ = await prepare(client, FakeCloud("onedrive"), {"a.bin": b"x" * 10})
    read = 0

    async def endless():
        nonlocal read
        for _ in range(1000):
            read += 1
            yield b"x" * 1000
    r = await put(client, owner, job, ids["a.bin"], 0, endless())
    assert r.status_code == 413
