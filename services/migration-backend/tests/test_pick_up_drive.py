"""The same as test_pick_up, against the simulated Google Drive, which keeps two files of one name side by side."""
import asyncio

import pytest
from conftest import auth, register
from test_drive_move import connect, google, plan  # noqa: F401
from test_local import CHUNK, WINDOW, mine, put, sha
from test_pick_up import OTHER, begin

from app import background
from app.connectors import gdrive


async def drive_upload(client, files):
    """An upload into the simulated Google Drive, which keeps two files of one name."""
    owner, _ = await register(client)
    await connect(client, owner, "dst", "full")
    cid = (await client.get("/api/connections", headers=auth(owner))).json()[0]["_id"]
    h = auth(owner)
    job = (await client.post("/api/jobs", headers=h, json={"source_type": "local", "target_type": "cloud", "cloud_provider": "google_drive", "transport": "cloud",
                                                            "chunk_size": CHUNK, "target_connection_id": cid})).json()["id"]
    await client.post(f"/api/jobs/{job}/manifest", headers=h, json={"final": True, "files": [{"path": p, "size": len(d), "sha256": sha(d)} for p, d in files.items()]})
    for step in ("analyze", "approve", "start"):
        assert (await client.post(f"/api/jobs/{job}/{step}", headers=h)).status_code == 200
    return owner, job, cid, {f["path"]: f["_id"] async for f in client.database.files.find({"job_id": job})}


async def test_a_file_that_drive_already_has_is_not_stored_twice(client, google):  # noqa: F811
    owner, job, cid, ids = await drive_upload(client, {"a.txt": b"hello"})
    await begin(client, owner, job, cid, WINDOW)
    google["dst"].add("a.txt", data=b"hello")                                          # arrived, but the answer was lost
    assert (await put(client, owner, job, ids["a.txt"], 0, b"hello")).json()["state"] == "verified"
    assert google["dst"].tree() == [("a.txt", b"hello")]
    assert (await client.post(f"/api/jobs/{job}/finish", headers=auth(owner))).json()["status"] == "completed"


@pytest.fixture
def slow(monkeypatch):
    """Lets other requests in while Drive is answering, as a real network does."""
    def wrap(name):
        real = getattr(gdrive.GoogleDrive, name)

        async def later(self, *a):
            r = await real(self, *a)
            done = asyncio.Event()
            asyncio.get_running_loop().call_later(0.003, done.set)
            await done.wait()
            return r
        monkeypatch.setattr(gdrive.GoogleDrive, name, later)
    for name in ("start_upload", "finish_upload"):
        wrap(name)


async def test_requests_that_overlap_never_double_a_file(client, google, slow):  # noqa: F811
    files = {f"f{i}.txt": b"data %d" % i for i in range(6)}
    owner, job, cid, ids = await drive_upload(client, files)

    async def window(name):
        if (await begin(client, owner, job, cid, name)).status_code != 200:
            return
        for p, d in files.items():
            await put(client, owner, job, ids[p], 0, d, name)
            await asyncio.gather(*(client.post(f"/api/jobs/{job}/local/files/{ids[p]}/finish", headers=mine(owner, name)) for _ in range(2)),
                                 put(client, owner, job, ids[p], 0, d, name))          # a retry while the first try is still being closed
            await client.post(f"/api/jobs/{job}/local/files/{ids[p]}/finish", headers=mine(owner, name))
    await asyncio.gather(window(WINDOW), window(OTHER))
    assert google["dst"].tree() == sorted(files.items())
    assert (await client.post(f"/api/jobs/{job}/finish", headers=auth(owner))).json()["status"] == "completed"


async def test_two_people_starting_one_copy_start_it_once(client, google):  # noqa: F811
    for i in range(6):
        google["src"].add(f"n{i}.txt", data=b"n%d" % i)
    await plan(client)
    db = client.database
    job, user = await db.jobs.find_one({}), await db.users.find_one({})
    conns = {c["access"]: c async for c in db.cloud_connections.find({})}
    r = await asyncio.gather(*(background.start(job, user, conns["read"], conns["full"], False) for _ in range(2)), return_exceptions=True)
    assert [type(x).__name__ for x in r] == ["dict", "HTTPException"] and r[1].status_code == 409
    await background.join(job["_id"])
    assert google["dst"].tree() == google["src"].tree()
