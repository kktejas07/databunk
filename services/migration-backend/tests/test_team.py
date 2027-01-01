from conftest import auth, register


async def add(client, owner, email, role, **kw):
    r = await client.post("/api/org/users", headers=auth(owner), json={"email": email, "name": email.split("@")[0], "role": role, "password": "correct-horse-battery", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def login(client, email):
    r = await client.post("/api/auth/login", json={"email": email, "password": "correct-horse-battery"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"], r.json()["refresh_token"]


async def test_list_shows_only_my_org_and_never_secrets(client):
    owner, _ = await register(client, "o@a.test", "A")
    await add(client, owner, "op@a.test", "operator")
    other, _ = await register(client, "o@b.test", "B")
    rows = (await client.get("/api/org/users", headers=auth(owner))).json()
    assert [r["email"] for r in rows] == ["o@a.test", "op@a.test"] and rows[0]["role"] == "owner"
    assert all(set(r) == {"id", "email", "name", "role", "created_at", "sign_in"} for r in rows) and rows[1]["sign_in"] == ["password"]
    op, _ = await login(client, "op@a.test")
    assert (await client.get("/api/org/users", headers=auth(op))).status_code == 403


async def test_role_change_takes_effect_at_once_and_is_audited(client):
    owner, _ = await register(client, "o@a.test", "A")
    uid = await add(client, owner, "u@a.test", "user")
    tok, _ = await login(client, "u@a.test")
    assert (await client.get("/api/audit/verify", headers=auth(tok))).status_code == 403
    r = await client.patch(f"/api/org/users/{uid}/role", headers=auth(owner), json={"role": "auditor"})
    assert r.status_code == 200 and r.json()["role"] == "auditor"
    assert (await client.get("/api/audit/verify", headers=auth(tok))).status_code == 200      # same token, new role
    actions = [e["action"] async for e in client.database.audit_events.find({})]
    assert "user_role_changed" in actions
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True


async def test_guard_rails_on_who_can_change_whom(client):
    owner, _ = await register(client, "o@a.test", "A")
    admin_id = await add(client, owner, "ad@a.test", "admin")
    other_admin = await add(client, owner, "ad2@a.test", "admin")
    user_id = await add(client, owner, "u@a.test", "user")
    admin, _ = await login(client, "ad@a.test")
    owner_id = (await client.get("/api/org/users", headers=auth(owner))).json()[0]["id"]
    H = lambda t: {"headers": auth(t)}  # noqa: E731
    assert (await client.patch(f"/api/org/users/{owner_id}/role", **H(admin), json={"role": "user"})).status_code == 409        # owner is fixed
    assert (await client.patch(f"/api/org/users/{admin_id}/role", **H(admin), json={"role": "user"})).status_code == 409        # not yourself
    assert (await client.patch(f"/api/org/users/{other_admin}/role", **H(admin), json={"role": "user"})).status_code == 403    # admins cannot touch admins
    assert (await client.patch(f"/api/org/users/{user_id}/role", **H(admin), json={"role": "admin"})).status_code == 403        # nor make admins
    r = await client.post("/api/org/users", **H(admin), json={"email": "ad3@a.test", "name": "N", "role": "admin", "password": "correct-horse-battery"})
    assert r.status_code == 403 and not await client.database.users.find_one({"email": "ad3@a.test"})                            # nor add one
    assert (await client.patch(f"/api/org/users/{user_id}/role", **H(admin), json={"role": "operator"})).status_code == 200
    assert (await client.patch(f"/api/org/users/{user_id}/role", **H(owner), json={"role": "admin"})).status_code == 200
    assert (await client.patch(f"/api/org/users/{user_id}/role", **H(owner), json={"role": "owner"})).status_code == 422
    assert (await client.delete(f"/api/org/users/{owner_id}", **H(admin))).status_code == 409
    assert (await client.delete(f"/api/org/users/{other_admin}", **H(admin))).status_code == 403
    assert (await client.delete(f"/api/org/users/{other_admin}", **H(owner))).status_code == 200


async def test_other_orgs_are_invisible(client):
    owner, _ = await register(client, "o@a.test", "A")
    other, _ = await register(client, "o@b.test", "B")
    victim = await add(client, other, "v@b.test", "user")
    assert (await client.patch(f"/api/org/users/{victim}/role", headers=auth(owner), json={"role": "admin"})).status_code == 404
    assert (await client.delete(f"/api/org/users/{victim}", headers=auth(owner))).status_code == 404


async def test_removed_user_is_locked_out_immediately(client):
    owner, _ = await register(client, "o@a.test", "A")
    uid = await add(client, owner, "u@a.test", "user")
    access, refresh = await login(client, "u@a.test")
    assert (await client.delete(f"/api/org/users/{uid}", headers=auth(owner))).json() == {"removed": True}
    assert (await client.get("/api/jobs", headers=auth(access))).status_code == 401
    assert (await client.post("/api/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    assert (await client.post("/api/auth/login", json={"email": "u@a.test", "password": "correct-horse-battery"})).status_code == 401
    assert "user_removed" in [e["action"] async for e in client.database.audit_events.find({})]
