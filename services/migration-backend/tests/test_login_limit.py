import asyncio
from datetime import datetime
from pathlib import Path

import httpx
from conftest import auth, register
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import resets
from app.config import settings
from app.main import app
from app.security import verify_password


async def login(client, email, password):
    return await client.post("/api/auth/login", json={"email": email, "password": password})


async def test_repeated_wrong_passwords_are_slowed_down_then_cleared_by_a_right_one(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 3)
    await register(client, "a@x.test", "A")
    for _ in range(3):
        assert (await login(client, "a@x.test", "wrong-password")).status_code == 401
    r = await login(client, "a@x.test", "correct-horse-battery")      # even the right password waits out the window
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    await client.database.login_failures.delete_many({})              # window passes
    assert (await login(client, "a@x.test", "correct-horse-battery")).status_code == 200
    for _ in range(2):
        assert (await login(client, "a@x.test", "wrong-password")).status_code == 401
    assert (await login(client, "a@x.test", "correct-horse-battery")).status_code == 200
    for _ in range(2):                                               # the right password cleared the earlier failures
        assert (await login(client, "a@x.test", "wrong-password")).status_code == 401


async def test_unknown_emails_are_counted_the_same_way(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 2)
    for _ in range(2):
        assert (await login(client, "nobody@x.test", "whatever-password")).status_code == 401
    assert (await login(client, "nobody@x.test", "whatever-password")).status_code == 429


async def test_other_accounts_are_not_affected(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 2)
    await register(client, "a@x.test", "A"); await register(client, "b@x.test", "B")
    for _ in range(2):
        await login(client, "a@x.test", "wrong-password")
    assert (await login(client, "a@x.test", "wrong-password")).status_code == 429
    assert (await login(client, "b@x.test", "correct-horse-battery")).status_code == 200


async def test_failure_records_carry_a_real_date_so_the_database_can_expire_them(client):
    await login(client, "nobody@x.test", "whatever-password")
    doc = await client.database.login_failures.find_one({"email": "nobody@x.test"})
    assert isinstance(doc["created"], datetime)
    indexes = await client.database.login_failures.index_information()
    assert any(i["key"][0][0] == "created" and i.get("expireAfterSeconds") for i in indexes.values())


def caller(client, ip):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(ip, 1234)), base_url="http://test")


async def test_a_strangers_wrong_guesses_do_not_keep_the_person_out(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 3)
    await register(client, "a@x.test", "A")
    async with caller(client, "203.0.113.9") as stranger, caller(client, "198.51.100.7") as person:
        for _ in range(3):
            assert (await login(stranger, "a@x.test", "wrong-password")).status_code == 401
        assert (await login(stranger, "a@x.test", "correct-horse-battery")).status_code == 429
        assert (await login(person, "a@x.test", "correct-horse-battery")).status_code == 200
        assert (await login(stranger, "a@x.test", "wrong-password")).status_code == 429     # the person's sign-in does not reset the stranger


async def test_guesses_from_many_places_are_held_back_together(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 3)
    monkeypatch.setattr(settings, "login_max_failures_total", 5)
    codes = []
    for n in range(6):
        async with caller(client, f"203.0.113.{n}") as c:
            codes.append((await login(c, "a@x.test", "wrong-password")).status_code)
    assert codes == [401] * 5 + [429]


async def test_one_ipv6_network_counts_as_one_caller(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 2)
    codes = []
    for ip in ("2001:db8:1:2::1", "2001:db8:1:2:ffff::9", "2001:db8:1:2::3", "2001:db8:1:3::1"):
        async with caller(client, ip) as c:
            codes.append((await login(c, "a@x.test", "wrong-password")).status_code)
    assert codes == [401, 401, 429, 401]


async def test_a_flood_from_many_places_does_not_keep_the_person_out(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures_total", 3)
    async with caller(client, "198.51.100.7") as home, caller(client, "198.51.100.8") as elsewhere:
        access, _ = await register(home, "a@x.test", "A")
        for n in range(4):
            async with caller(client, f"203.0.113.{n}") as c:
                r = await login(c, "a@x.test", "wrong-password")
        assert r.status_code == 429
        assert (await login(elsewhere, "a@x.test", "correct-horse-battery")).status_code == 429       # a new place has to wait, or use a link
        assert (await login(home, "a@x.test", "correct-horse-battery")).status_code == 200
        r = await elsewhere.post("/api/auth/password", headers=auth(access), json={"current": "correct-horse-battery", "new": "a-new-long-password"})
        assert r.status_code == 200                                                                   # signed in: the flood does not count
        for _ in range(settings.login_max_failures):
            await login(home, "a@x.test", "wrong-password")
        assert (await login(home, "a@x.test", "a-new-long-password")).status_code == 429               # a known place has its own limit still
        me = (await home.get("/api/auth/me", headers=auth(r.json()["access_token"]))).json()
        assert "known_places" not in me
    user = await client.database.users.find_one({"email": "a@x.test"})
    assert len(user["known_places"]) == 2 and "198.51" not in str(user)


async def test_a_reset_link_works_during_a_flood_and_makes_the_new_place_known(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures_total", 2)
    await register(client, "a@x.test", "A")

    async def flood(start):
        for n in range(start, start + 3):
            async with caller(client, f"203.0.113.{n}") as c:
                await login(c, "a@x.test", "wrong-password")
    await flood(0)
    code = await resets.create(client.database, await client.database.users.find_one({"email": "a@x.test"}))
    async with caller(client, "198.51.100.8") as c:
        assert (await login(c, "a@x.test", "correct-horse-battery")).status_code == 429
        assert (await c.post("/api/auth/reset", json={"code": code, "password": "a-new-long-password"})).status_code == 200
        await flood(10)
        assert (await login(c, "a@x.test", "a-new-long-password")).status_code == 200


async def test_a_refresh_token_does_not_change_the_known_places(client):
    _, refresh = await register(client, "a@x.test", "A")
    before = (await client.database.users.find_one({"email": "a@x.test"}))["known_places"]
    for n in range(6):
        async with caller(client, f"203.0.113.{n}") as c:
            refresh = (await c.post("/api/auth/refresh", json={"refresh_token": refresh})).json()["refresh_token"]
    assert (await client.database.users.find_one({"email": "a@x.test"}))["known_places"] == before


async def test_guesses_sent_at_the_same_moment_all_count(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures", 4)
    await register(client, "a@x.test", "A")
    codes = [r.status_code for r in await asyncio.gather(*(login(client, "a@x.test", "wrong-password") for _ in range(30)))]
    assert codes.count(401) <= 4 and set(codes) <= {401, 429}


async def test_only_the_proxy_may_say_who_the_caller_is():
    line = next(x for x in (Path(__file__).parents[1] / "Dockerfile").read_text().splitlines() if x.startswith("ENV FORWARDED_ALLOW_IPS="))
    seen = {}

    async def inner(scope, receive, send):
        seen["ip"] = scope["client"][0]
    proxied = ProxyHeadersMiddleware(inner, trusted_hosts=line.split("=", 1)[1])
    for sender, header, real in (("10.0.1.5", "203.0.113.9", "203.0.113.9"), ("172.18.0.3", "1.1.1.1, 203.0.113.9", "203.0.113.9"),
                                 ("203.0.113.9", "1.1.1.1", "203.0.113.9")):
        await proxied({"type": "http", "client": (sender, 1), "scheme": "http", "headers": [(b"x-forwarded-for", header.encode())]}, None, None)
        assert seen["ip"] == real


async def test_one_place_cannot_try_many_accounts(client, monkeypatch):
    monkeypatch.setattr(settings, "login_max_failures_place", 5)
    async with caller(client, "198.51.100.7") as home, caller(client, "203.0.113.9") as stranger:
        await register(home, "a@x.test", "A")
        codes = [(await login(stranger, f"p{n}@x.test", "wrong-password")).status_code for n in range(7)]
        assert codes == [401] * 5 + [429] * 2
        for n in range(6):
            await login(home, f"p{n}@x.test", "wrong-password")
        assert (await login(home, "a@x.test", "correct-horse-battery")).status_code == 200        # a place this person used before


async def test_an_unknown_email_costs_the_same_password_check(client, monkeypatch):
    checked = []
    monkeypatch.setattr("app.routers.auth.verify_password", lambda p, stored: checked.append(stored) or verify_password(p, stored))
    await register(client, "a@x.test", "A")
    await client.database.users.insert_one({"_id": "g", "org_id": "o", "email": "g@x.test", "role": "user", "password": None})     # Google only
    for email in ("a@x.test", "nobody@x.test", "g@x.test"):
        assert (await login(client, email, "wrong-password")).status_code == 401
    assert len(checked) == 3 and all(c.startswith("scrypt$") for c in checked)
