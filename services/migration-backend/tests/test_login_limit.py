from datetime import datetime

from conftest import register

from app.config import settings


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
