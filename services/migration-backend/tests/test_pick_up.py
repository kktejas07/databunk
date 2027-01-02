"""A plan or an upload that was left unfinished can be picked up later, on any device, by anyone who may run moves."""
from conftest import auth, register
from test_cloud import FakeCloud
from test_local import CHUNK, FILES, WINDOW, fast, mine, prepare, put, send, sha  # noqa: F401
from test_team import login

LOCAL = {"source_type": "local", "target_type": "cloud", "cloud_provider": "onedrive", "transport": "cloud", "chunk_size": CHUNK}


async def test_a_job_keeps_its_destination_and_only_from_the_same_workspace(client):
    owner, job, _, cid = await prepare(client, FakeCloud("onedrive"))
    r = await client.post("/api/jobs", headers=auth(owner), json={**LOCAL, "target_connection_id": cid})
    assert r.status_code == 201
    assert (await client.get(f"/api/jobs/{r.json()['id']}", headers=auth(owner))).json()["target_connection_id"] == cid
    assert (await client.post("/api/jobs", headers=auth(owner), json={**LOCAL, "cloud_provider": "dropbox", "target_connection_id": cid})).status_code == 404
    other, _ = await register(client, "z@z.test", "Z")
    assert (await client.post("/api/jobs", headers=auth(other), json={**LOCAL, "target_connection_id": cid})).status_code == 404


async def test_files_that_wait_for_approval_are_listed_and_laid_out_with_the_rest(client):
    owner, _, _, cid = await prepare(client, FakeCloud("onedrive"))
    job = (await client.post("/api/jobs", headers=auth(owner), json={**LOCAL, "target_connection_id": cid})).json()["id"]
    await client.post(f"/api/jobs/{job}/manifest", headers=auth(owner), json={"final": True, "files": [
        {"path": p, "size": 3, "sha256": sha(p.encode())} for p in ("a/x.pdf", "b/x.pdf", "c.txt")]})
    await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    await client.database.files.update_one({"job_id": job, "path": "b/x.pdf"}, {"$set": {"decision": "pending_approval"}})
    await client.post(f"/api/jobs/{job}/organize", headers=auth(owner), json={"layout": "by_type", "preview": False})
    targets = [f["target_path"] async for f in client.database.files.find({"job_id": job})]
    assert len({t.lower() for t in targets}) == 3 and "b/x.pdf" not in targets
    assert (await client.get(f"/api/jobs/{job}", headers=auth(owner))).json()["renamed_to_avoid_clash"] == 1
    row = next(m for m in (await client.get("/api/moves", headers=auth(owner))).json() if m["id"] == job)
    assert row["needs_approval"] == 1
    page = (await client.get(f"/api/jobs/{job}/resume?skip=1&limit=1", headers=auth(owner))).json()
    assert page["remaining_files"] == 3 and [f["path"] for f in page["files"]] == ["b/x.pdf"]
    await client.database.jobs.update_one({"_id": job}, {"$set": {"status": "transferring"}})
    assert (await client.get(f"/api/jobs/{job}/resume", headers=auth(owner))).json()["remaining_files"] == 2


async def test_an_upload_can_end_without_the_files_that_are_gone(client):
    dst = FakeCloud("onedrive")
    owner, job, ids, _ = await prepare(client, dst)
    await send(client, owner, job, ids["docs/a.txt"], FILES["docs/a.txt"])
    big = ids["photos/big.bin"]
    assert (await put(client, owner, job, big, 0, FILES["photos/big.bin"][:CHUNK])).status_code == 200
    assert (await client.post(f"/api/jobs/{job}/finish", headers=auth(owner))).status_code == 409
    other, _ = await register(client, "z@z.test", "Z")
    assert (await client.post(f"/api/jobs/{job}/local/give-up", headers=mine(other))).status_code == 404
    assert (await client.post(f"/api/jobs/{job}/local/give-up", headers=mine(owner))).json() == {"files": 1}
    assert (await put(client, owner, job, big, 1, FILES["photos/big.bin"][CHUNK:2 * CHUNK])).status_code == 409
    assert (await client.post(f"/api/jobs/{job}/finish", headers=auth(owner))).json()["status"] == "completed_with_errors"
    rep = (await client.get(f"/api/jobs/{job}/report", headers=auth(owner))).json()
    assert [f["path"] for f in rep["failed_files"]] == ["photos/big.bin"] and rep["totals"]["verified"]["files"] == 1 and rep["audit"]["ok"]
    assert (await client.post(f"/api/jobs/{job}/local/give-up", headers=mine(owner))).status_code == 409


OTHER = "window-two-123456"


async def begin(client, owner, job, cid, window):
    return await client.post(f"/api/jobs/{job}/local/begin", headers=auth(owner), json={"target_connection_id": cid, "confirm_server_relay": True, "window": window})


async def test_one_window_at_a_time_sends_an_upload(client, monkeypatch):
    dst = FakeCloud("onedrive")
    owner, job, ids, cid = await prepare(client, dst)
    a, data = ids["docs/a.txt"], FILES["docs/a.txt"]
    assert (await client.get("/api/moves", headers=auth(owner))).json()[0]["uploading"] is True
    assert (await begin(client, owner, job, cid, OTHER)).status_code == 423
    assert (await put(client, owner, job, a, 0, data, OTHER)).status_code == 423
    for path in (f"local/files/{a}/finish", "local/give-up"):
        assert (await client.post(f"/api/jobs/{job}/{path}", headers=mine(owner, OTHER))).status_code == 423
    assert (await client.post(f"/api/jobs/{job}/local/release", headers=mine(owner, OTHER))).json() == {"released": False}
    await client.post("/api/org/users", headers=auth(owner), json={"email": "op@a.test", "name": "Op", "role": "operator", "password": "correct-horse-battery"})
    op, _ = await login(client, "op@a.test")
    assert (await put(client, op, job, a, 0, data)).status_code == 423                  # the same window name, but another person
    assert (await client.post(f"/api/jobs/{job}/local/release", headers=mine(op))).json() == {"released": False}
    assert (await send(client, owner, job, a, data))["state"] == "verified"
    assert (await client.post(f"/api/jobs/{job}/local/release", headers=mine(owner))).json() == {"released": True}
    assert (await client.get("/api/moves", headers=auth(owner))).json()[0]["uploading"] is False
    assert (await begin(client, owner, job, cid, OTHER)).status_code == 200
    assert (await begin(client, owner, job, cid, WINDOW)).status_code == 423
    from app import localupload
    later = localupload.time.time() + localupload.LEASE_SECONDS + 1                     # the other window vanished
    monkeypatch.setattr(localupload.time, "time", lambda: later)
    assert (await begin(client, owner, job, cid, WINDOW)).status_code == 200
    assert (await put(client, owner, job, ids["photos/big.bin"], 0, FILES["photos/big.bin"][:CHUNK], OTHER)).status_code == 423
