import re

import pytest
from conftest import auth, register
from test_team import add

from app import beta
from app.config import settings
from app.routers import auth as auth_routes

OLD, NEW = "correct-horse-battery", "a-new-long-password"


@pytest.fixture(autouse=True)
def app_address(monkeypatch):
    monkeypatch.setattr(settings, "app_return_urls", ["https://app.example.test/"])


async def login(client, email, password):
    return (await client.post("/api/auth/login", json={"email": email, "password": password})).status_code


async def link(client, email):
    [d] = await beta.reset(client.database, email)
    assert d["email"] == email
    return re.search(r"https://app\.example\.test/#reset=(\S+)", d["body"]).group(1)


async def test_change_password_ends_other_sign_ins(client):
    access, refresh = await register(client, "a@x.test")
    r = await client.post("/api/auth/password", headers=auth(access), json={"current": OLD, "new": NEW})
    assert r.status_code == 200
    assert (await client.post("/api/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    assert (await client.post("/api/auth/refresh", json={"refresh_token": r.json()["refresh_token"]})).status_code == 200
    assert (await login(client, "a@x.test", OLD), await login(client, "a@x.test", NEW)) == (401, 200)


async def test_change_password_needs_the_current_one_and_guessing_is_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 3)
    access, _ = await register(client, "a@x.test")
    post = lambda c, n=NEW: client.post("/api/auth/password", headers=auth(access), json={"current": c, "new": n})  # noqa: E731
    assert (await post(OLD, "short")).status_code == 422
    assert [(await post("wrong")).status_code for _ in range(4)] == [400, 400, 400, 429]
    await client.database.login_failures.delete_many({})
    assert await login(client, "a@x.test", OLD) == 200


async def test_reset_link_works_once_for_that_person_only(client):
    t, refresh = await register(client, "a@x.test")
    await add(client, t, "b@x.test", "user")
    code = await link(client, "a@x.test")
    assert code not in str([d async for d in client.database.password_resets.find()])
    use = lambda c: client.post("/api/auth/reset", json={"code": c, "password": NEW})  # noqa: E731
    assert (await use("made-up")).status_code == 400
    assert (await use(code)).status_code == 200
    assert (await use(code)).status_code == 400
    assert (await client.post("/api/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    assert await login(client, "a@x.test", NEW) == 200 and await login(client, "b@x.test", OLD) == 200
    assert "password_reset" in [e["action"] async for e in client.database.audit_events.find()]


async def test_old_replaced_and_removed_reset_links_do_not_work(client):
    t, _ = await register(client, "o@x.test")
    uid = await add(client, t, "b@x.test", "user")
    use = lambda c: client.post("/api/auth/reset", json={"code": c, "password": NEW})  # noqa: E731
    first, second = await link(client, "b@x.test"), await link(client, "b@x.test")
    assert (await use(first)).status_code == 400
    await client.database.password_resets.update_many({}, {"$set": {"expires_at": "2020-01-01T00:00:00+00:00"}})
    assert (await use(second)).status_code == 400
    third = await link(client, "b@x.test")
    await client.delete(f"/api/org/users/{uid}", headers=auth(t))
    assert (await use(third)).status_code == 400
    with pytest.raises(SystemExit):
        await beta.reset(client.database, "nobody@x.test")


async def test_someone_locked_out_or_without_a_password_can_use_the_link(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 1)
    t, _ = await register(client, "o@x.test")
    await client.post("/api/org/users", headers=auth(t), json={"email": "g@x.test", "name": "G", "role": "user"})     # Google only
    assert await login(client, "g@x.test", "guess-guess") == 401
    code = await link(client, "g@x.test")
    assert (await client.post("/api/auth/reset", json={"code": code, "password": NEW})).status_code == 200
    assert await login(client, "g@x.test", NEW) == 200


async def test_a_reset_ends_every_sign_in_at_once_even_one_being_renewed_right_then(client, monkeypatch):
    access, refresh = await register(client, "a@x.test")
    code = await link(client, "a@x.test")
    real, late = auth_routes.issue_tokens, {}

    async def slow(db, user):                       # a renewal that read the account before the reset and answers after it
        if not late:
            late["started"] = True
            r = await client.post("/api/auth/reset", json={"code": code, "password": NEW})
            late["reset"] = r.json()
        return await real(db, user)
    monkeypatch.setattr(auth_routes, "issue_tokens", slow)
    stolen = (await client.post("/api/auth/refresh", json={"refresh_token": refresh})).json()
    for token in (access, stolen["access_token"]):
        assert (await client.get("/api/auth/me", headers=auth(token))).status_code == 401
    assert (await client.post("/api/auth/refresh", json={"refresh_token": stolen["refresh_token"]})).status_code == 401
    me = await client.get("/api/auth/me", headers=auth(late["reset"]["access_token"]))
    assert me.status_code == 200 and "password_version" not in me.json()
    assert (await client.post("/api/auth/refresh", json={"refresh_token": late["reset"]["refresh_token"]})).status_code == 200


async def test_a_change_with_the_old_password_cannot_undo_a_reset(client, monkeypatch):
    access, _ = await register(client, "a@x.test")
    code = await link(client, "a@x.test")
    real = auth_routes._password_ok

    async def checked_then_reset(*a, **k):
        user = await real(*a, **k)
        assert (await client.post("/api/auth/reset", json={"code": code, "password": NEW})).status_code == 200
        return user
    monkeypatch.setattr(auth_routes, "_password_ok", checked_then_reset)
    r = await client.post("/api/auth/password", headers=auth(access), json={"current": OLD, "new": "the-thiefs-password"})
    assert r.status_code == 401
    monkeypatch.setattr(auth_routes, "_password_ok", real)
    assert (await login(client, "a@x.test", "the-thiefs-password"), await login(client, "a@x.test", NEW)) == (401, 200)
