import hashlib

from conftest import auth, register

from app import cloudcopy
from app.cloudcopy import ProviderError, QuotaExceeded, RemoteFile


class FakeCloud:
    """In-memory provider. `files` maps path -> bytes."""
    def __init__(self, name, files=None, report_hash=True):
        self.name, self.files, self.report_hash = name, dict(files or {}), report_hash
        self.uploads, self.puts, self.fail_puts, self.quota_after, self.corrupt = {}, 0, 0, None, False

    async def list_files(self):
        for p, d in self.files.items():
            yield RemoteFile(p, len(d), hashlib.sha256(d).hexdigest() if self.report_hash else None)

    async def read(self, path, offset, length):
        return self.files[path][offset:offset + length]

    async def start_upload(self, path, size):
        self.uploads[path] = bytearray()
        return path

    async def put(self, upload_id, offset, data):
        if self.fail_puts:
            self.fail_puts -= 1
            raise ProviderError("boom")
        if self.quota_after is not None and self.puts >= self.quota_after:
            raise QuotaExceeded(7200)
        self.puts += 1
        self.uploads[upload_id][offset:offset + len(data)] = data

    async def finish_upload(self, upload_id):
        data = bytes(self.uploads[upload_id])
        if self.corrupt:
            data = b"X" + data[1:]
        self.files[upload_id] = data
        return RemoteFile(upload_id, len(data), hashlib.sha256(data).hexdigest() if self.report_hash else None)


CHUNK = 1024 * 1024
DATA = {"a.txt": b"hello" * 100, "big.bin": bytes(range(256)) * 4096 * 2 + b"tail", "c.bin": b"z" * (CHUNK + 5)}


async def setup(client, src, dst, email="owner@acme.test"):
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: src
    cloudcopy.PROVIDERS["onedrive"] = lambda tok: dst
    owner, _ = await register(client, email, email.split("@")[0])
    r = await client.post("/api/jobs", headers=auth(owner), json={
        "source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
        "cloud_provider": "onedrive", "transport": "cloud", "chunk_size": CHUNK})
    assert r.status_code == 201, r.text
    job = r.json()["id"]
    r = await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_token": "t"})
    assert r.status_code == 200 and r.json()["files"] == 3, r.text
    assert (await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))).status_code == 200
    r = await client.post(f"/api/jobs/{job}/approve", headers=auth(owner), json={})
    assert r.status_code == 200, r.text
    assert (await client.post(f"/api/jobs/{job}/start", headers=auth(owner))).status_code == 200
    return owner, job


def relay(client, owner, job, **kw):
    return client.post(f"/api/jobs/{job}/cloud/relay", headers=auth(owner),
                       json={"source_token": "a", "target_token": "b", "confirm_server_relay": True, **kw})


async def test_cloud_job_validation(client):
    owner, _ = await register(client)
    bad = {"source_type": "cloud", "target_type": "device", "transport": "cloud"}
    assert (await client.post("/api/jobs", headers=auth(owner), json={**bad, "source_cloud_provider": "dropbox"})).status_code == 400
    assert (await client.post("/api/jobs", headers=auth(owner), json={**bad, "target_type": "cloud", "cloud_provider": "s3"})).status_code == 400


async def test_relay_needs_explicit_confirmation(client):
    owner, job = await setup(client, FakeCloud("google_drive", DATA), FakeCloud("onedrive"))
    r = await client.post(f"/api/jobs/{job}/cloud/relay", headers=auth(owner),
                          json={"source_token": "a", "target_token": "b"})
    assert r.status_code == 400


async def test_full_copy_is_verified_and_audited(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job = await setup(client, src, dst)
    r = await relay(client, owner, job)
    assert r.json() == {"verified": 3, "failed": 0, "remaining": 0, "paused_for_quota": False, "retry_after_seconds": None}
    assert dst.files == DATA
    files = [f async for f in client.database.files.find({"job_id": job})]
    assert {f["state"] for f in files} == {"verified"} and {f["verified_by"] for f in files} == {"provider_hash"}
    actions = [e["action"] async for e in client.database.audit_events.find({})]
    assert "cloud_relay_started" in actions
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True


async def test_quota_pauses_then_resumes_without_recopying_verified_files(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    dst.quota_after = 2
    owner, job = await setup(client, src, dst)
    r = (await relay(client, owner, job)).json()
    assert r["paused_for_quota"] and r["retry_after_seconds"] == 7200 and r["remaining"] >= 1
    first_verified = r["verified"]
    dst.quota_after = None
    r = (await relay(client, owner, job)).json()
    assert r["remaining"] == 0 and r["failed"] == 0 and first_verified + r["verified"] == 3
    assert dst.files == DATA


async def test_transient_errors_are_retried_then_file_fails(client, monkeypatch):
    async def nosleep(_): pass
    monkeypatch.setattr(cloudcopy.asyncio, "sleep", nosleep)
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    dst.fail_puts = 2                                  # recovers on the third attempt
    owner, job = await setup(client, src, dst)
    r = (await relay(client, owner, job)).json()
    assert r["verified"] == 3 and r["failed"] == 0

    src2, dst2 = FakeCloud("google_drive", {"a.txt": b"abc" * 10, "b.txt": b"def" * 10, "c.txt": b"ghi" * 10}), FakeCloud("onedrive")
    dst2.fail_puts = 3
    owner2, job2 = await setup(client, src2, dst2, "two@acme.test")
    r = (await relay(client, owner2, job2)).json()
    assert r["failed"] == 1 and r["verified"] == 2


async def test_corrupted_copy_is_detected_and_never_marked_verified(client):
    src, dst = FakeCloud("google_drive", {"a.txt": b"abc" * 100, "b.txt": b"def" * 100, "c.txt": b"ghi" * 100}), FakeCloud("onedrive")
    dst.corrupt = True
    owner, job = await setup(client, src, dst)
    r = (await relay(client, owner, job)).json()
    assert r["verified"] == 0
    states = {f["state"] async for f in client.database.files.find({"job_id": job})}
    assert "verified" not in states


async def test_non_admin_cannot_relay_and_unknown_connector_is_501(client):
    owner, job = await setup(client, FakeCloud("google_drive", {"a": b"1", "b": b"2", "c": b"3"}), FakeCloud("onedrive"))
    await client.post("/api/org/users", headers=auth(owner), json={
        "email": "op@acme.test", "password": "correct-horse-battery", "name": "Oscar", "role": "operator"})
    op = (await client.post("/api/auth/login", json={"email": "op@acme.test", "password": "correct-horse-battery"})).json()["access_token"]
    assert (await relay(client, op, job)).status_code == 403
    del cloudcopy.PROVIDERS["onedrive"]
    assert (await relay(client, owner, job)).status_code == 501
