import httpx
from cryptography.fernet import Fernet
from urllib.parse import parse_qs, urlparse

from conftest import NONCE, connect_cloud, auth, register

from app import cloudcopy, oauth
from app.config import settings
from test_health import FakeDrive, rf


WEB = "https://app.example.test/"


class FakeGoogle:
    """Simulated Google token, about and revoke endpoints."""
    def __init__(self):
        self.revoked, self.refresh_calls, self.fail_refresh, self.no_refresh_token = [], 0, False, False

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/token"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert form["client_id"] == "cid" and form["client_secret"] == "csecret"
            if form["grant_type"] == "authorization_code":
                assert form["code"] == "good-code" and form["redirect_uri"] == "https://api.test/api/oauth/google/callback"
                body = {"access_token": "AT1"} if self.no_refresh_token else {"access_token": "AT1", "refresh_token": "RT-secret"}
                return httpx.Response(200, json=body)
            self.refresh_calls += 1
            if self.fail_refresh:
                return httpx.Response(400, json={"error": "invalid_grant"})
            assert form["refresh_token"] == "RT-secret"
            return httpx.Response(200, json={"access_token": f"AT-fresh-{self.refresh_calls}"})
        if "drive/v3/about" in url:
            return httpx.Response(200, json={"user": {"emailAddress": "me@gmail.com"}})
        if url.endswith("/revoke"):
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200, json={})
        return httpx.Response(404)


def configure(monkeypatch, google):
    for k, v in {"google_client_id": "cid", "google_client_secret": "csecret", "oauth_redirect_base": "https://api.test",
                 "token_enc_key": Fernet.generate_key().decode()}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(oauth, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(google.handler)))


async def connect(client, owner, google, access="read"):
    return await connect_cloud(client, owner, access=access)


async def test_not_set_up_gives_clear_error(client, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "")
    owner, _ = await register(client, "o1@acme.test", "o1")
    monkeypatch.setattr(settings, "app_return_urls", [WEB])
    r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "google_drive", "return_to": WEB, "nonce": NONCE})
    assert r.status_code == 503 and "not set up" in r.json()["detail"]


async def test_connect_stores_only_an_encrypted_refresh_token_and_is_audited(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    owner, _ = await register(client, "o2@acme.test", "o2")
    q, cb = await connect(client, owner, g)
    assert q["scope"] == "https://www.googleapis.com/auth/drive.readonly" and q["access_type"] == "offline"
    assert q["redirect_uri"] == "https://api.test/api/oauth/google/callback" and q["client_id"] == "cid"
    assert cb.status_code == 200 and cb.json()["account"] == "me@gmail.com" and "RT-secret" not in cb.text
    stored = await client.database.cloud_connections.find_one({})
    assert "RT-secret" not in str(stored) and "AT1" not in str(stored)
    assert oauth.unseal(stored["refresh_token"]) == "RT-secret"
    listed = (await client.get("/api/connections", headers=auth(owner))).json()
    assert len(listed) == 1 and listed[0]["account"] == "me@gmail.com" and "refresh_token" not in listed[0]
    assert "cloud_connected" in [e["action"] async for e in client.database.audit_events.find({})]


async def test_state_is_one_time_and_page_never_echoes_input(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    owner, _ = await register(client, "o3@acme.test", "o3")
    q, cb = await connect(client, owner, g)
    again = await client.get("/api/oauth/google/callback", params={"code": "good-code", "state": q["state"]})
    assert again.status_code == 400 and "expired" in again.text
    bad = await client.get("/api/oauth/google/callback", params={"error": "<script>alert(1)</script>", "state": "x"})
    assert bad.status_code == 400 and "<script>" not in bad.text
    assert await client.database.cloud_connections.count_documents({}) == 1


async def test_missing_refresh_token_is_refused(client, monkeypatch):
    g = FakeGoogle(); g.no_refresh_token = True; configure(monkeypatch, g)
    owner, _ = await register(client, "o4@acme.test", "o4")
    _, cb = await connect(client, owner, g)
    assert cb.status_code == 400 and await client.database.cloud_connections.count_documents({}) == 0


async def test_health_check_with_saved_connection_uses_fresh_token_and_org_isolation(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    seen = []
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: (seen.append(tok), FakeDrive([rf("a/x.pdf", b"AA"), rf("b/x.pdf", b"AA")]))[1]
    owner, _ = await register(client, "o5@acme.test", "o5")
    await connect(client, owner, g)
    cid = (await client.get("/api/connections", headers=auth(owner))).json()[0]["_id"]
    r = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "google_drive", "connection_id": cid})
    assert r.status_code == 200 and r.json()["duplicates"]["extra_copies"] == 1 and seen == ["AT-fresh-1"]
    both = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "google_drive", "connection_id": cid, "token": "t"})
    assert both.status_code == 400
    other, _ = await register(client, "o6@other.test", "o6")
    r = await client.post("/api/cloud/health-check", headers=auth(other), json={"provider": "google_drive", "connection_id": cid})
    assert r.status_code == 404
    assert (await client.delete(f"/api/connections/{cid}", headers=auth(other))).status_code == 404


async def test_read_only_connection_cannot_be_a_destination_and_revoked_account_asks_to_reconnect(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    cloudcopy.PROVIDERS["google_drive"] = lambda tok: FakeDrive([])
    cloudcopy.PROVIDERS["onedrive"] = lambda tok: FakeDrive([])
    owner, _ = await register(client, "o7@acme.test", "o7")
    await connect(client, owner, g)
    cid = (await client.get("/api/connections", headers=auth(owner))).json()[0]["_id"]
    job = (await client.post("/api/jobs", headers=auth(owner), json={
        "source_type": "cloud", "source_cloud_provider": "onedrive", "target_type": "cloud", "cloud_provider": "google_drive",
        "transport": "cloud", "chunk_size": 1024 * 1024})).json()["id"]
    await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_token": "t"})
    await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))
    await client.post(f"/api/jobs/{job}/approve", headers=auth(owner), json={})
    await client.post(f"/api/jobs/{job}/start", headers=auth(owner))
    r = await client.post(f"/api/jobs/{job}/cloud/relay", headers=auth(owner),
                          json={"source_token": "a", "target_connection_id": cid, "confirm_server_relay": True})
    assert r.status_code == 409 and "full access" in r.json()["detail"]
    g.fail_refresh = True
    r = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "google_drive", "connection_id": cid})
    assert r.status_code == 409 and "connected again" in r.json()["detail"]
    assert (await client.get("/api/connections", headers=auth(owner))).json()[0]["status"] == "needs_reconnect"


async def test_disconnect_revokes_and_deletes(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    owner, _ = await register(client, "o8@acme.test", "o8")
    await connect(client, owner, g, access="full")
    cid = (await client.get("/api/connections", headers=auth(owner))).json()[0]["_id"]
    assert (await client.delete(f"/api/connections/{cid}", headers=auth(owner))).json() == {"disconnected": True, "revoked": True}
    assert g.revoked == ["RT-secret"] and await client.database.cloud_connections.count_documents({}) == 0
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True


async def test_cors_only_for_listed_origins():
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    import importlib, app.main as m
    old = settings.cors_origins
    try:
        settings.cors_origins = ["https://app.example"]
        importlib.reload(m)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://t") as c:
            ok = await c.options("/api/health", headers={"Origin": "https://app.example", "Access-Control-Request-Method": "GET"})
            bad = await c.options("/api/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        assert ok.headers.get("access-control-allow-origin") == "https://app.example"
        assert "access-control-allow-origin" not in bad.headers
    finally:
        settings.cors_origins = old
        importlib.reload(m)


async def test_only_the_person_who_started_can_finish_and_only_in_the_same_browser(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    monkeypatch.setattr(settings, "app_return_urls", [WEB, "databunk://auth"])
    owner, _ = await register(client, "back@acme.test", "back")
    other, _ = await register(client, "other@other.test", "other")
    db = client.database

    async def redirect(return_to=WEB, **params):
        r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "google_drive", "return_to": return_to, "nonce": NONCE})
        assert r.status_code == 200, r.text
        state = parse_qs(urlparse(r.json()["authorize_url"]).query)["state"][0]
        to = (await client.get("/api/oauth/google/callback", params={"state": state, **params})).headers["location"]
        return to, state

    async def finish(who, ticket, nonce=NONCE):
        return (await client.post("/api/oauth/finish", headers=auth(who) if who else {}, json={"code": ticket, "nonce": nonce})).status_code
    assert (await redirect(error="<script>"))[0] == f"{WEB}?connect_error=denied"
    for who, nonce, want in ((other, NONCE, 403), (owner, "x" * 48, 403), (owner, "é" * 40, 403), (None, NONCE, 401)):
        to, state = await redirect(code="good-code")
        held = await db.oauth_states.find_one({"purpose": "connect"})
        assert "good-code" not in str(held) and await db.cloud_connections.count_documents({}) == 0      # the redirect connects nothing
        assert await finish(owner, state) == 400                                                         # the known state is not the code
        ticket = to.split("connect_code=")[1]
        assert await finish(who, ticket, nonce) == want
        if want == 403:
            assert await finish(owner, ticket) == 400                                                    # a refused code is used up
        await db.oauth_states.delete_many({})
    to, _ = await redirect("databunk://auth", code="good-code")
    assert to.startswith("databunk://auth?connect_code=")
    ticket = to.split("connect_code=")[1]
    await db.oauth_states.update_one({"_id": ticket}, {"$set": {"expires_at": "2020-01-01T00:00:00+00:00"}})
    assert await finish(owner, ticket) == 400 and await db.cloud_connections.count_documents({}) == 0
    ticket = (await redirect(code="good-code"))[0].split("connect_code=")[1]
    assert await finish(owner, ticket) == 200 and await finish(owner, ticket) == 400
    assert await db.cloud_connections.count_documents({}) == 1 and await db.oauth_states.count_documents({}) == 0
    r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "google_drive", "return_to": "https://evil.test/", "nonce": NONCE})
    assert r.status_code == 400


async def test_a_provider_outage_is_named_and_does_not_sign_the_account_out(client, monkeypatch):
    g = FakeGoogle(); configure(monkeypatch, g)
    owner, _ = await register(client, "out@acme.test", "out")
    await connect(client, owner, g)
    cid = (await client.get("/api/connections", headers=auth(owner))).json()[0]["_id"]

    def unreachable(request):
        raise httpx.ConnectError("no route")
    for answer in (unreachable, lambda r: httpx.Response(503), lambda r: httpx.Response(429)):
        monkeypatch.setattr(oauth, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
        r = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "google_drive", "connection_id": cid})
        assert r.status_code == 502 and "did not answer" in r.json()["detail"]
        assert (await client.get("/api/connections", headers=auth(owner))).json()[0]["status"] == "connected"
        _, r = await connect(client, owner, g)
        assert r.status_code == 502 and "did not answer" in r.json()["detail"]
