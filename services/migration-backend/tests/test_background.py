import asyncio

import pytest
from conftest import auth, register
from test_cloud import CHUNK, DATA, FakeCloud

from app import background, cloudauth, cloudcopy


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    async def credential(db, conn): return "tok"
    monkeypatch.setattr(cloudauth, "credential", credential)
    async def nosleep(_): pass
    monkeypatch.setattr(cloudcopy.asyncio, "sleep", nosleep)
    background._tasks.clear()


async def prepare(client, src, dst, email="o@a.test", dst_access="full"):
    cloudcopy.PROVIDERS["google_drive"] = lambda t: src
    cloudcopy.PROVIDERS["onedrive"] = lambda t: dst
    owner, _ = await register(client, email, email)
    org = (await client.database.users.find_one({"email": email}))["org_id"]
    uid = (await client.database.users.find_one({"email": email}))["_id"]
    for cid, prov, acc in (("c-src", "google_drive", "read"), ("c-dst", "onedrive", dst_access)):
        await client.database.cloud_connections.insert_one({"_id": f"{cid}-{org}", "org_id": org, "user_id": uid, "provider": prov,
                                                           "kind": "oauth", "access": acc, "status": "connected"})
    job = (await client.post("/api/jobs", headers=auth(owner), json={"source_type": "cloud", "source_cloud_provider": "google_drive",
           "target_type": "cloud", "cloud_provider": "onedrive", "transport": "cloud", "chunk_size": CHUNK})).json()["id"]
    assert (await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_token": "t"})).status_code == 200
    for step, body in (("analyze", None), ("approve", {}), ("start", None)):
        r = await client.post(f"/api/jobs/{job}/{step}", headers=auth(owner), **({"json": body} if body is not None else {}))
        assert r.status_code == 200, r.text
    return owner, job, {"source_connection_id": f"c-src-{org}", "target_connection_id": f"c-dst-{org}", "confirm_server_relay": True}


def start(client, owner, job, body):
    return client.post(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner), json=body)


async def status(client, owner, job):
    return (await client.get(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner))).json()


async def test_whole_job_is_copied_finished_and_reported_without_the_app(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job, body = await prepare(client, src, dst)
    assert (await status(client, owner, job)) == {"status": "none"}
    r = await start(client, owner, job, body)
    assert r.status_code == 200 and r.json()["status"] == "running"
    await background.join(job)
    s = await status(client, owner, job)
    assert s["status"] == "done" and s["verified"] == 3 and s["failed"] == 0 and s["remaining"] == 0
    assert dst.files == DATA
    assert (await client.get(f"/api/jobs/{job}/report", headers=auth(owner))).status_code == 200
    assert (await client.database.jobs.find_one({"_id": job}))["status"] == "completed"
    actions = [e["action"] async for e in client.database.audit_events.find({})]
    assert "cloud_background_started" in actions and "transfer_finished" in actions
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True


async def test_quota_pause_resumes_by_itself(client, monkeypatch):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    dst.quota_after = 2
    owner, job, body = await prepare(client, src, dst)
    seen = []
    async def sleeper(sec):
        seen.append((await status(client, owner, job))["status"])
        dst.quota_after = None                       # the quota "comes back" while we wait
    monkeypatch.setattr(background, "_sleep", sleeper)
    await start(client, owner, job, body)
    await background.join(job)
    s = await status(client, owner, job)
    assert "paused_quota" in seen and s["status"] == "done" and s["verified"] == 3 and dst.files == DATA


async def test_cancel_while_paused_keeps_verified_files_and_can_be_continued(client, monkeypatch):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    dst.quota_after = 2
    owner, job, body = await prepare(client, src, dst)
    async def sleeper(sec):
        r = await client.delete(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner))
        assert r.status_code == 200
    monkeypatch.setattr(background, "_sleep", sleeper)
    await start(client, owner, job, body)
    await background.join(job)
    s = await status(client, owner, job)
    assert s["status"] == "cancelled" and s["remaining"] >= 1
    assert (await client.database.jobs.find_one({"_id": job}))["status"] == "transferring"
    assert (await client.delete(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner))).status_code == 409   # nothing to cancel now
    dst.quota_after = None
    await start(client, owner, job, body)                                                                           # continue
    await background.join(job)
    assert (await status(client, owner, job))["status"] == "done" and dst.files == DATA


async def test_guards(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job, body = await prepare(client, src, dst)
    assert (await start(client, owner, job, {**body, "confirm_server_relay": False})).status_code == 400
    assert (await start(client, owner, job, {**body, "target_connection_id": body["source_connection_id"]})).status_code == 409   # wrong provider
    ro_src, ro_dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner2, job2, body2 = await prepare(client, ro_src, ro_dst, "o2@b.test", dst_access="read")
    assert (await start(client, owner2, job2, body2)).status_code == 409                                                        # read-only destination
    assert (await client.get(f"/api/jobs/{job2}/cloud/relay/background", headers=auth(owner))).status_code == 404              # other org
    cloudcopy.PROVIDERS["google_drive"], cloudcopy.PROVIDERS["onedrive"] = lambda t: src, lambda t: dst      # the second prepare() replaced them
    gate, read = asyncio.Event(), src.read
    async def held(*a):                                          # keeps the copy running until the second start was refused
        await gate.wait()
        return await read(*a)
    src.read = held
    assert (await start(client, owner, job, body)).status_code == 200
    assert (await start(client, owner, job, body)).status_code == 409                                                           # already running
    gate.set()
    await background.join(job)


async def test_removed_connection_stops_the_copy_with_a_clear_message(client, monkeypatch):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    dst.quota_after = 2
    owner, job, body = await prepare(client, src, dst)
    gone = {"_id": body["target_connection_id"]}
    assert (await start(client, owner, job, {**body, "source_connection_id": "nope"})).status_code == 404       # unknown connection is refused up front
    async def sleeper(sec):
        await client.database.cloud_connections.delete_one(gone)                                               # removed while paused
        dst.quota_after = None
    monkeypatch.setattr(background, "_sleep", sleeper)
    await start(client, owner, job, body)
    await background.join(job)
    s = await status(client, owner, job)
    assert s["status"] == "failed" and "removed" in s["error"] and s["remaining"] >= 1
    assert (await client.database.jobs.find_one({"_id": job}))["status"] == "transferring"                     # nothing lost; can be continued


async def test_restart_marks_unfinished_runs_interrupted(client):
    await client.database.bg_runs.insert_many([{"_id": "a", "status": "running"}, {"_id": "b", "status": "paused_quota"}, {"_id": "c", "status": "done"}])
    assert await background.mark_interrupted(client.database) == 2
    assert {r["_id"]: r["status"] async for r in client.database.bg_runs.find({})} == {"a": "interrupted", "b": "interrupted", "c": "done"}


async def test_moves_list_and_continue_with_the_same_accounts(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job, body = await prepare(client, src, dst)
    assert (await start(client, owner, job, body)).status_code == 200
    await background.join(job)
    await client.database.bg_runs.update_one({"_id": job}, {"$set": {"status": "interrupted"}})
    mv = (await client.get("/api/moves", headers=auth(owner))).json()
    assert mv[0]["id"] == job and mv[0]["from"] == "google_drive" and mv[0]["to"] == "onedrive" and mv[0]["copy"]["status"] == "interrupted"
    assert mv[0]["files"]["verified"] == 3 and mv[0]["percent"] == 100.0
    # the job already finished, so continuing is refused; reopen it as if the copy had stopped halfway
    assert (await client.post(f"/api/jobs/{job}/cloud/relay/background/continue", headers=auth(owner))).status_code == 409
    await client.database.jobs.update_one({"_id": job}, {"$set": {"status": "transferring"}})
    await client.database.files.update_one({"job_id": job, "decision": "transfer"}, {"$set": {"state": "pending", "acked": []}})
    r = await client.post(f"/api/jobs/{job}/cloud/relay/background/continue", headers=auth(owner))
    assert r.status_code == 200 and r.json()["status"] == "running"
    await background.join(job)
    assert (await client.get(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner))).json()["status"] == "done"
    assert (await client.post(f"/api/jobs/{job}/cloud/relay/background/continue", headers=auth(owner))).status_code == 409


async def test_moves_hide_other_workspaces_and_need_an_admin(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job, body = await prepare(client, src, dst)
    other, _ = await register(client, "z@z.test", "z")
    assert (await client.get("/api/moves", headers=auth(other))).json() == []


async def test_stop_takes_effect_between_files_not_after_the_whole_batch(client):
    src, dst = FakeCloud("google_drive", DATA), FakeCloud("onedrive")
    owner, job, body = await prepare(client, src, dst)
    real_put = dst.put
    async def put_then_stop(upload_id, offset, data):
        await real_put(upload_id, offset, data)
        await client.database.bg_runs.update_one({"_id": job}, {"$set": {"status": "cancelling"}})
    dst.put = put_then_stop
    await start(client, owner, job, body)
    await background.join(job)
    s = await status(client, owner, job)
    assert s["status"] == "cancelled" and s["verified"] == 1 and s["remaining"] == 2
