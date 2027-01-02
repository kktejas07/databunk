"""What each role may do. Operators and users run whole moves with accounts an admin connected; auditors only read."""
import pytest
from conftest import auth, register
from test_drive_move import connect, google  # noqa: F401  (google is a fixture)
from test_team import add, login

from app import background


async def move(client, who, ids):
    """The whole journey the app takes, as this person."""
    async def post(path, body=None):
        r = await client.post(f"/api{path}", headers=auth(who), json=body)
        assert r.status_code in (200, 201), f"{path}: {r.text}"
        return r.json()
    assert len((await client.get("/api/connections", headers=auth(who))).json()) == 2
    report = await post("/cloud/health-check", {"provider": "google_drive", "connection_id": ids["read"]})
    job = (await post("/jobs", {"source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
                                "cloud_provider": "google_drive", "transport": "cloud"}))["id"]
    await post(f"/jobs/{job}/cloud/scan", {"source_connection_id": ids["read"], "hash_missing": True})
    for step, body in (("analyze", None), ("organize", {"layout": "keep", "preview": False}), ("approve", None), ("start", None),
                       ("cloud/relay/background", {"source_connection_id": ids["read"], "target_connection_id": ids["full"], "confirm_server_relay": True})):
        await post(f"/jobs/{job}/{step}", body)
    await background.join(job)
    return job, report["id"]


async def workspace(client, google):
    google["src"].add("a.txt", data=b"hello")
    owner, _ = await register(client)
    await connect(client, owner, "src", "read")
    await connect(client, owner, "dst", "full")
    return owner, {c["access"]: c["_id"] for c in (await client.get("/api/connections", headers=auth(owner))).json()}


@pytest.mark.parametrize("role", ["operator", "user"])
async def test_operators_and_users_can_run_a_whole_move_but_not_manage_accounts_or_people(client, google, role):  # noqa: F811
    owner, ids = await workspace(client, google)
    await add(client, owner, "p@a.test", role)
    who, _ = await login(client, "p@a.test")
    job, _ = await move(client, who, ids)
    [row] = (await client.get("/api/moves", headers=auth(who))).json()
    assert (row["id"], row["copy"]["status"], row["files"]["verified"]) == (job, "done", 1)
    assert google["dst"].tree() == [("a.txt", b"hello")]
    for call in (client.post("/api/oauth/start", headers=auth(who), json={"provider": "google_drive", "access": "read"}),
                 client.delete(f"/api/connections/{ids['read']}", headers=auth(who)), client.get("/api/org/users", headers=auth(who)),
                 client.post("/api/org/users", headers=auth(who), json={"email": "x@a.test", "name": "X", "role": "user"}),
                 client.post(f"/api/jobs/{job}/report/share", headers=auth(who), json={})):
        assert (await call).status_code == 403


@pytest.mark.parametrize("role", ["operator", "user"])
async def test_operators_and_users_cannot_bring_their_own_account(client, google, role):  # noqa: F811
    """A token in the request can belong to anyone. It would let them copy the company's files into a private account."""
    owner, ids = await workspace(client, google)
    await add(client, owner, "p@a.test", role)
    who, _ = await login(client, "p@a.test")
    google["dst"].signed_out = False
    mine = google["dst"].new_token()

    async def post(path, body=None, as_=who):
        return await client.post(f"/api{path}", headers=auth(as_), json=body)
    job = (await post("/jobs", {"source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
                                "cloud_provider": "google_drive", "transport": "cloud"})).json()["id"]
    assert (await post("/cloud/health-check", {"provider": "google_drive", "token": mine})).status_code == 403
    assert (await post(f"/jobs/{job}/cloud/scan", {"source_token": mine})).status_code == 403
    assert (await post(f"/jobs/{job}/cloud/scan", {"source_connection_id": ids["read"], "hash_missing": True})).status_code == 200
    for step in ("analyze", "approve", "start"):
        assert (await post(f"/jobs/{job}/{step}")).status_code == 200
    own_target = {"source_connection_id": ids["read"], "target_token": mine, "confirm_server_relay": True}
    own_source = {"source_token": mine, "target_connection_id": ids["full"], "confirm_server_relay": True}
    assert (await post(f"/jobs/{job}/cloud/relay", own_target)).status_code == 403
    assert (await post(f"/jobs/{job}/cloud/relay", own_source)).status_code == 403
    assert (await post(f"/jobs/{job}/cloud/relay/background", own_target)).status_code == 422      # takes connected accounts only
    assert (await post(f"/jobs/{job}/local/begin", {"target_token": mine})).status_code == 422
    assert google["dst"].tree() == []
    assert (await post(f"/jobs/{job}/cloud/relay", own_target, as_=owner)).status_code == 200      # the owner still can
    assert google["dst"].tree() == [("a.txt", b"hello")]


async def test_auditors_read_moves_and_reports_and_change_nothing(client, google):  # noqa: F811
    owner, ids = await workspace(client, google)
    await add(client, owner, "p@a.test", "auditor")
    who, _ = await login(client, "p@a.test")
    job, health = await move(client, owner, ids)
    for path in ("/moves", f"/jobs/{job}/report", f"/jobs/{job}/plan", f"/jobs/{job}/cloud/relay/background", f"/cloud/health-check/{health}"):
        assert (await client.get(f"/api{path}", headers=auth(who))).status_code == 200, path
    body = {"source_connection_id": ids["read"], "target_connection_id": ids["full"], "confirm_server_relay": True}
    for path, b in (("/cloud/health-check", {"provider": "google_drive", "connection_id": ids["read"]}), (f"/jobs/{job}/cloud/scan", {}),
                    (f"/jobs/{job}/organize", {}), (f"/jobs/{job}/cloud/relay", body), (f"/jobs/{job}/cloud/relay/background", body),
                    (f"/jobs/{job}/cloud/relay/background/continue", None), (f"/jobs/{job}/local/begin", {"target_connection_id": "x", "window": "w" * 16}),
                    (f"/jobs/{job}/local/give-up", None), (f"/jobs/{job}/local/release", None)):
        assert (await client.post(f"/api{path}", headers={**auth(who), "X-Upload-Window": "w" * 16}, json=b)).status_code == 403, path
    assert (await client.delete(f"/api/jobs/{job}/cloud/relay/background", headers=auth(who))).status_code == 403
    assert (await client.get("/api/connections", headers=auth(who))).status_code == 403


async def test_another_workspace_still_sees_nothing(client, google):  # noqa: F811
    owner, ids = await workspace(client, google)
    job, health = await move(client, owner, ids)
    other, _ = await register(client, "o@b.test", "B")
    await add(client, other, "a@b.test", "auditor")
    who, _ = await login(client, "a@b.test")
    assert (await client.get("/api/moves", headers=auth(who))).json() == []
    for path in (f"/jobs/{job}/report", f"/jobs/{job}/cloud/relay/background", f"/cloud/health-check/{health}"):
        assert (await client.get(f"/api{path}", headers=auth(who))).status_code == 404
