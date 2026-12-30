import re

import pytest
from conftest import add_device, auth, make_job, register

from app import beta
from app.config import settings
from app.security import new_id, now

URL = "https://app.example.test/"


@pytest.fixture(autouse=True)
def invite_only(monkeypatch):
    monkeypatch.setattr(settings, "signup", "invite")
    monkeypatch.setattr(settings, "app_return_urls", [URL, "databunk://auth"])


async def sign_up(client, email, code=None):
    return await client.post("/api/auth/register", json={"email": email, "password": "correct-horse-battery", "name": "N", "org_name": "O",
                                                         **({"invite": code} if code else {})})


async def drafts(*args, **kw):
    return [d async for d in beta.invite(*args, **kw)]


def code_of(d):
    return re.search(re.escape(URL) + r"#invite=(\S+)", d["body"]).group(1)


async def test_only_invited_people_can_sign_up_and_only_once(client):
    assert (await client.get("/api/auth/signup")).json() == {"invite_only": True}
    assert (await sign_up(client, "a@x.test")).status_code == 403
    assert (await sign_up(client, "a@x.test", "made-up")).status_code == 403
    [d] = await drafts(client.database, ["A@x.test"], 10)
    code = code_of(d)
    assert code not in str([i async for i in client.database.invites.find()])          # only a hash is kept
    assert (await sign_up(client, "someone-else@x.test", code)).status_code == 403     # and it is not used up by that
    assert (await sign_up(client, "a@x.test", code)).status_code == 201
    await client.database.users.delete_many({})
    assert (await sign_up(client, "a@x.test", code)).status_code == 403


async def test_old_and_replaced_invitations_do_not_work(client):
    db = client.database
    first = code_of((await drafts(db, ["a@x.test"], 1))[0])
    second = code_of((await drafts(db, ["a@x.test"], 1, again=True))[0])
    assert (await sign_up(client, "a@x.test", first)).status_code == 403
    await db.invites.update_one({"email": "a@x.test"}, {"$set": {"expires_at": "2020-01-01T00:00:00+00:00"}})
    assert (await sign_up(client, "a@x.test", second)).status_code == 403


async def test_a_mistyped_setting_keeps_signup_closed(client, monkeypatch):
    monkeypatch.setattr(settings, "signup", "opne")
    assert (await sign_up(client, "a@x.test")).status_code == 403


async def test_each_run_drafts_the_next_people_and_skips_bad_or_known_addresses(client):
    db = client.database
    waitlist = ["one@x.test", "ONE@x.test ", "=cmd@x.test", "a@b.test\nBcc: c@d.test", "two@x.test", "three@x.test"]
    assert [d["email"] for d in await drafts(db, waitlist, 2)] == ["one@x.test", "two@x.test"]
    assert [d["email"] for d in await drafts(db, waitlist, 2)] == ["three@x.test"]
    assert await drafts(db, waitlist, 2) == []
    assert "{" not in (await drafts(db, ["four@x.test"], 1))[0]["body"]


async def test_reconnect_reminder_is_one_email_per_person_shortly_before_the_seven_days_end(client, monkeypatch):
    from datetime import timedelta
    monkeypatch.setattr(settings, "signup", "open")
    await register(client, "a@x.test")
    user = await client.database.users.find_one({})
    for account, age in (("old@x.test", 6), ("new@x.test", 5.5), ("fresh@x.test", 1), ("gone@x.test", 8)):
        await client.database.cloud_connections.insert_one({
            "_id": new_id(), "org_id": user["org_id"], "user_id": user["_id"], "provider": "google_drive", "status": "connected",
            "account": account, "created_at": "2020-01-01T00:00:00+00:00", "signed_in_at": (now() - timedelta(days=age)).isoformat()})
    [d] = await beta.reconnect(client.database)
    assert d["email"] == "a@x.test" and "old@x.test" in d["body"] and "new@x.test" in d["body"]
    assert "fresh@x.test" not in d["body"] and "gone@x.test" not in d["body"]


async def test_feedback_is_asked_once(client, monkeypatch):
    monkeypatch.setattr(settings, "signup", "open")
    await register(client, "a@x.test")
    user = await client.database.users.find_one({})
    for i, status in enumerate(("done", "done", "failed")):
        await client.database.bg_runs.insert_one({"_id": str(i), "user_id": user["_id"], "org_id": user["org_id"], "status": status})
    assert [d["email"] for d in await beta.feedback(client.database)] == ["a@x.test"]
    assert await beta.feedback(client.database) == []


async def test_forget_removes_every_trace_of_one_workspace_and_nothing_else(client, monkeypatch):
    monkeypatch.setattr(settings, "signup", "open")
    db, tokens = client.database, {}
    for who in ("gone@x.test", "stays@y.test"):
        tokens[who], _ = await register(client, who)
        h = auth(tokens[who])
        await client.post("/api/org/users", headers=h, json={"email": f"team-{who}", "name": "T", "role": "user"})
        a, b = [await add_device(client, tokens[who], n) for n in ("Old", "New")]
        code = (await client.post("/api/pairings", headers=h, json={"source_device_id": a})).json()["code"]
        await client.post("/api/pairings/claim", headers=h, json={"code": code, "target_device_id": b})
        job = await make_job(client, tokens[who], a, b)
        await client.post(f"/api/jobs/{job}/manifest", headers=h, json={"files": [{"path": "private.txt", "size": 1, "sha256": "0" * 64}], "final": True})
        await client.post("/api/policy/templates/standard", headers=h)
    org = (await db.users.find_one({"email": "gone@x.test"}))["org_id"]

    async def dump():
        return {n: [d async for d in db[n].find()] for n in await db.list_collection_names()}

    before = await dump()
    assert (await beta.forget(db, "gone@x.test", yes=False))["users"] == 2
    assert await dump() == before                                                       # looking deletes nothing
    ids = [org] + [d["_id"] for docs in before.values() for d in docs if org in (d.get("org_id"), d["_id"])]
    await beta.forget(db, "gone@x.test", yes=True)
    after = await dump()
    left = str(after)
    assert "gone@x.test" not in left and not [i for i in ids if i in left]
    assert after == {n: [d for d in docs if d in after[n]] for n, docs in before.items()}
    assert len(after["users"]) == 2 and len(after["files"]) == 1
    assert (await client.get("/api/auth/me", headers=auth(tokens["gone@x.test"]))).status_code == 401
    assert (await client.get("/api/auth/me", headers=auth(tokens["stays@y.test"]))).status_code == 200


async def test_forget_refuses_a_team_member(client, monkeypatch):
    monkeypatch.setattr(settings, "signup", "open")
    t, _ = await register(client, "o@x.test")
    await client.post("/api/org/users", headers=auth(t), json={"email": "m@x.test", "name": "T", "role": "user"})
    with pytest.raises(SystemExit):
        await beta.forget(client.database, "m@x.test", yes=True)
    assert await client.database.users.count_documents({}) == 2


async def test_a_failed_signup_does_not_use_up_the_invitation(client, monkeypatch):
    from app.routers import auth as authmod
    code = code_of((await drafts(client.database, ["a@x.test"], 1))[0])

    class Broken:
        def __getattr__(self, name):
            if name == "orgs":
                raise RuntimeError("database went away")
            return getattr(client.database, name)

    with monkeypatch.context() as m:
        m.setattr(authmod, "get_db", Broken)
        with pytest.raises(RuntimeError):
            await sign_up(client, "a@x.test", code)
    assert (await sign_up(client, "a@x.test", code)).status_code == 201


async def test_links_already_written_survive_a_crash(client):
    run = beta.invite(client.database, ["a@x.test", "b@x.test"], 2)
    first = await anext(run)
    await run.aclose()
    assert first["email"] == "a@x.test"
    assert [d["email"] for d in await drafts(client.database, ["a@x.test", "b@x.test"], 2)] == ["b@x.test"]


async def test_forget_says_when_google_did_not_confirm(client, monkeypatch, capsys):
    monkeypatch.setattr(settings, "signup", "open")
    await register(client, "a@x.test")
    u = await client.database.users.find_one({})
    await client.database.cloud_connections.insert_one({"_id": "c", "org_id": u["org_id"], "provider": "google_drive", "account": "old@x.test", "refresh_token": "x"})
    await beta.forget(client.database, "a@x.test", yes=True)          # no key is set, so the token cannot even be read
    assert "did not confirm" in capsys.readouterr().err and await client.database.cloud_connections.count_documents({}) == 0


async def test_removing_a_team_member_leaves_their_own_invitation_alone(client, monkeypatch):
    db = client.database
    code = code_of((await drafts(db, ["m@x.test"], 1))[0])
    monkeypatch.setattr(settings, "signup", "open")
    t, _ = await register(client, "o@x.test")
    uid = (await client.post("/api/org/users", headers=auth(t), json={"email": "m@x.test", "name": "T", "role": "user"})).json()["id"]
    assert (await client.delete(f"/api/org/users/{uid}", headers=auth(t))).status_code == 200
    monkeypatch.setattr(settings, "signup", "invite")
    assert await drafts(db, ["m@x.test"], 1) == []                     # no second invitation
    assert (await sign_up(client, "m@x.test", code)).status_code == 201  # and nobody else could cancel the first


async def test_every_draft_checks_the_address(client, monkeypatch):
    monkeypatch.setattr(settings, "signup", "open")
    await register(client, "=cmd@x.test")
    u = await client.database.users.find_one({})
    await client.database.bg_runs.insert_one({"_id": "1", "user_id": u["_id"], "org_id": u["org_id"], "status": "done"})
    from datetime import timedelta
    await client.database.cloud_connections.insert_one({"_id": "c", "org_id": u["org_id"], "user_id": u["_id"], "provider": "google_drive",
        "status": "connected", "account": "a@x.test", "signed_in_at": (now() - timedelta(days=6)).isoformat()})
    assert await beta.reconnect(client.database) == [] and await beta.feedback(client.database) == []
