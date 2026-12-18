import httpx
from cryptography.fernet import Fernet
from urllib.parse import parse_qs, urlparse

from conftest import auth, register

from app import oauth
from app.config import settings

WEB = "https://app.test/"
NONCE = "n" * 40


class Google:
    def __init__(self, email="ann@acme.test", verified=True, sub="sub-1"):
        self.profile = {"email": email, "email_verified": verified, "sub": sub, "name": "Ann"}
        self.token_ok = True

    def handler(self, request):
        url = str(request.url)
        if url.endswith("/token"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert form["redirect_uri"] == "https://api.test/api/auth/google/callback" and form["client_secret"] == "csecret"
            return httpx.Response(200 if self.token_ok else 400, json={"access_token": "AT"} if self.token_ok else {"error": "invalid_grant"})
        if "userinfo" in url:
            assert request.headers["authorization"] == "Bearer AT"
            return httpx.Response(200, json=self.profile)
        return httpx.Response(404)


def configure(monkeypatch, g):
    for k, v in {"google_client_id": "cid", "google_client_secret": "csecret", "oauth_redirect_base": "https://api.test",
                 "app_return_urls": [WEB, "databunk://auth"], "token_enc_key": Fernet.generate_key().decode()}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(oauth, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(g.handler)))


async def sign_in(client, return_to=WEB, nonce=NONCE):
    r = await client.post("/api/auth/google/start", json={"return_to": return_to, "nonce": nonce})
    assert r.status_code == 200, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["authorize_url"]).query).items()}
    assert q["scope"] == "openid email profile"                 # identity only, never Drive
    cb = await client.get("/api/auth/google/callback", params={"code": "c", "state": q["state"]})
    return cb, {k: v[0] for k, v in parse_qs(urlparse(cb.headers.get("location", "")).query).items()}


async def test_existing_invited_user_signs_in_once_with_matching_nonce(client, monkeypatch):
    configure(monkeypatch, Google())
    owner, _ = await register(client, "boss@acme.test", "boss")
    r = await client.post("/api/org/users", headers=auth(owner), json={"email": "Ann@acme.test", "name": "Ann", "role": "operator"})
    assert r.status_code == 201                                 # no password: Google-only
    cb, q = await sign_in(client)
    assert cb.status_code == 302 and cb.headers["location"].startswith(WEB) and "login_code" in q
    bad = await client.post("/api/auth/exchange", json={"code": q["login_code"], "nonce": "x" * 40})
    assert bad.status_code == 401                               # wrong nonce also burns the code
    assert (await client.post("/api/auth/exchange", json={"code": q["login_code"], "nonce": NONCE})).status_code == 401
    cb, q = await sign_in(client)
    ok = await client.post("/api/auth/exchange", json={"code": q["login_code"], "nonce": NONCE})
    assert ok.status_code == 200
    me = await client.get("/api/auth/me", headers=auth(ok.json()["access_token"]))
    assert me.json()["email"] == "ann@acme.test" and me.json()["role"] == "operator" and "google_sub" not in me.json()
    events = [e async for e in client.database.audit_events.find({"action": "sign_in"})]
    assert len(events) == 1 and events[0]["detail"] == {"method": "google"} and "AT" not in str(events[0])
    assert (await client.get("/api/audit/verify", headers=auth(owner))).json()["ok"] is True


async def test_password_login_refused_for_google_only_user(client, monkeypatch):
    configure(monkeypatch, Google())
    owner, _ = await register(client, "boss2@acme.test", "boss2")
    await client.post("/api/org/users", headers=auth(owner), json={"email": "ann@acme.test", "name": "Ann", "role": "user"})
    r = await client.post("/api/auth/login", json={"email": "ann@acme.test", "password": ""})
    assert r.status_code == 401


async def test_unknown_email_is_not_given_an_account(client, monkeypatch):
    configure(monkeypatch, Google(email="stranger@evil.test"))
    cb, q = await sign_in(client)
    assert q == {"sign_in": "no_account"} and await client.database.users.count_documents({}) == 0


async def test_unverified_email_and_failed_exchange_are_refused(client, monkeypatch):
    g = Google(verified=False); configure(monkeypatch, g)
    owner, _ = await register(client, "ann@acme.test", "ann-pass-123")
    assert (await sign_in(client))[1] == {"sign_in": "unverified"}
    g.profile["email_verified"] = True; g.token_ok = False
    assert (await sign_in(client))[1] == {"sign_in": "failed"}


async def test_second_google_account_with_same_email_is_refused(client, monkeypatch):
    g = Google(sub="sub-A"); configure(monkeypatch, g)
    await register(client, "ann@acme.test", "ann-pass-123")
    assert "login_code" in (await sign_in(client))[1]           # first use links this Google account
    g.profile["sub"] = "sub-B"
    assert (await sign_in(client))[1] == {"sign_in": "failed"}


async def test_return_address_must_be_allowlisted_and_states_are_not_interchangeable(client, monkeypatch):
    configure(monkeypatch, Google())
    r = await client.post("/api/auth/google/start", json={"return_to": "https://evil.test/", "nonce": NONCE})
    assert r.status_code == 400
    owner, _ = await register(client, "boss3@acme.test", "boss3")
    st = parse_qs(urlparse((await client.post("/api/auth/google/start", json={"return_to": WEB, "nonce": NONCE})).json()["authorize_url"]).query)["state"][0]
    # A sign-in state must not be accepted by the Drive connection callback.
    r = await client.get("/api/oauth/google/callback", params={"code": "c", "state": st})
    assert r.status_code == 400
    # And a sign-in state still works once, then never again.
    assert (await client.get("/api/auth/google/callback", params={"code": "c", "state": st})).status_code == 302
    assert (await client.get("/api/auth/google/callback", params={"code": "c", "state": st})).status_code == 400


async def test_not_set_up(client, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "")
    r = await client.post("/api/auth/google/start", json={"return_to": WEB, "nonce": NONCE})
    assert r.status_code == 503
