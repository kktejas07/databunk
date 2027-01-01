import hashlib
import json
from urllib.parse import parse_qs, urlparse

import asyncssh
import boto3
import pytest
import pytest_asyncio
from conftest import auth, register
from cryptography.fernet import Fernet
from moto import mock_aws

from app import cloudauth, oauth
from app.config import settings


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    for k, v in {"token_enc_key": Fernet.generate_key().decode(), "aws_account_id": "111122223333", "allow_private_hosts": True,
                 "dropbox_client_id": "", "dropbox_client_secret": "", "oauth_redirect_base": "https://api.test"}.items():
        monkeypatch.setattr(settings, k, v)
    with mock_aws():
        yield


class Auth(asyncssh.SSHServer):
    def begin_auth(self, username): return True
    def password_auth_supported(self): return True
    def validate_password(self, username, password): return (username, password) == ("bob", "pw")


@pytest_asyncio.fixture
async def sftp_server(tmp_path):
    root = tmp_path / "root"
    (root / "data" / "sub").mkdir(parents=True)
    (root / "data" / "one.txt").write_bytes(b"first file")
    (root / "data" / "sub" / "two.bin").write_bytes(bytes(range(256)) * 5000)
    key = asyncssh.generate_private_key("ssh-ed25519")
    acc = await asyncssh.listen("127.0.0.1", 0, server_factory=Auth, server_host_keys=[key],
                                sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=str(root).encode()))
    yield {"port": acc.sockets[0].getsockname()[1], "pub": key.export_public_key().decode().strip()}
    acc.close()
    await acc.wait_closed()


async def test_catalog_says_what_is_ready(client, monkeypatch):
    owner, _ = await register(client)
    items = {i["id"]: i for i in (await client.get("/api/providers", headers=auth(owner))).json()}
    assert not items["dropbox"]["available"] and items["s3"]["available"] and items["sftp"]["available"]
    assert items["icloud"]["kind"] == "device" and not items["icloud"]["available"]
    monkeypatch.setattr(settings, "dropbox_client_id", "d"); monkeypatch.setattr(settings, "dropbox_client_secret", "s")
    items = {i["id"]: i for i in (await client.get("/api/providers", headers=auth(owner))).json()}
    assert items["dropbox"]["available"]


BACK = {"return_to": "https://app.example.test/", "nonce": "n" * 48}


async def test_dropbox_sign_in_asks_for_offline_access_and_least_scope(client, monkeypatch):
    monkeypatch.setattr(settings, "app_return_urls", [BACK["return_to"]])
    owner, _ = await register(client)
    r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "dropbox", **BACK})
    assert r.status_code == 503
    monkeypatch.setattr(settings, "dropbox_client_id", "dcid"); monkeypatch.setattr(settings, "dropbox_client_secret", "dsec")
    r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "dropbox", "access": "read", **BACK})
    u = urlparse(r.json()["authorize_url"]); q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.netloc == "www.dropbox.com" and q["token_access_type"] == "offline" and q["redirect_uri"] == "https://api.test/api/oauth/dropbox/callback"
    assert "files.content.write" not in q["scope"] and "files.content.read" in q["scope"]


async def test_s3_role_setup_and_verification(client):
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="my-data")
    owner, _ = await register(client)
    r = await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "my-data", "prefix": "in", "access": "read"})
    assert r.status_code == 200, r.text
    body = r.json(); t = body["template"]
    ext = (await client.database.cloud_connections.find_one({"_id": body["connection_id"]}))["external_id"]
    assert ext in t and "111122223333" in t and "arn:aws:s3:::my-data/in/*" in t
    assert "PutObject" not in t and "s3:GetObject" in t                       # read access cannot write
    full = (await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "my-data", "access": "full"})).json()["template"]
    assert "PutObject" in full
    for bad in ({"bucket": "UPPER_bad"}, {"bucket": "my-data", "prefix": "../x"}, {"bucket": "my-data", "prefix": "a'b"}):
        assert (await client.post("/api/connections/s3/start", headers=auth(owner), json=bad)).status_code in (400, 422)
    assert (await client.post(f"/api/connections/s3/{body['connection_id']}/verify", headers=auth(owner), json={"role_arn": "not-an-arn"})).status_code == 400
    r = await client.post(f"/api/connections/s3/{body['connection_id']}/verify", headers=auth(owner),
                          json={"role_arn": "arn:aws:iam::999988887777:role/DatabunkAccess-x"})
    assert r.status_code == 200 and r.json()["status"] == "connected"
    conn = await client.database.cloud_connections.find_one({"_id": body["connection_id"]})
    cred = json.loads(await cloudauth.credential(client.database, conn))
    assert cred["bucket"] == "my-data" and cred["token"] and "role_arn" not in cred
    other, _ = await register(client, "x@other.test", "x")
    assert (await client.post(f"/api/connections/s3/{body['connection_id']}/verify", headers=auth(other), json={"role_arn": "arn:aws:iam::1:role/x"})).status_code in (400, 404)


async def test_s3_not_set_up_gives_clear_error(client, monkeypatch):
    monkeypatch.setattr(settings, "aws_account_id", "")
    owner, _ = await register(client)
    r = await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "my-data"})
    assert r.status_code == 503


async def test_server_login_is_checked_pinned_sealed_and_never_returned(client, sftp_server):
    owner, _ = await register(client)
    body = {"provider": "sftp", "host": "127.0.0.1", "port": sftp_server["port"], "username": "bob", "password": "pw", "base_path": "data"}
    bad = await client.post("/api/connections/server", headers=auth(owner), json={**body, "password": "wrong"})
    assert bad.status_code == 409 and "wrong" not in bad.text
    r = await client.post("/api/connections/server", headers=auth(owner), json=body)
    assert r.status_code == 200 and r.json()["account"] == "bob@127.0.0.1" and "\"pw\"" not in r.text and "secret" not in r.text
    stored = await client.database.cloud_connections.find_one({})
    assert "\"pw\"" not in json.dumps({k: v for k, v in stored.items() if k != "secret"}, default=str) and json.loads(oauth.unseal(stored["secret"]))["password"] == "pw"
    assert stored["host_key"] == sftp_server["pub"]
    assert (await client.get("/api/connections", headers=auth(owner))).json()[0]["kind"] == "password"


async def test_private_addresses_and_plain_http_are_refused_by_default(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_private_hosts", False)
    owner, _ = await register(client)
    for host in ("127.0.0.1", "169.254.169.254", "10.0.0.5", "localhost"):
        r = await client.post("/api/connections/server", headers=auth(owner),
                              json={"provider": "sftp", "host": host, "username": "u", "password": "p"})
        assert r.status_code == 400, host
    r = await client.post("/api/connections/server", headers=auth(owner),
                          json={"provider": "webdav", "url": "http://example.com/dav", "username": "u", "password": "p"})
    assert r.status_code == 400 and "https" in r.json()["detail"]
    assert await client.database.cloud_connections.count_documents({}) == 0


async def test_move_from_sftp_server_into_s3_end_to_end(client, sftp_server):
    s3 = boto3.client("s3", region_name="us-east-1"); s3.create_bucket(Bucket="dest-bucket")
    owner, _ = await register(client)
    sf = (await client.post("/api/connections/server", headers=auth(owner), json={
        "provider": "sftp", "host": "127.0.0.1", "port": sftp_server["port"], "username": "bob", "password": "pw", "base_path": "data"})).json()["_id"]
    c = (await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "dest-bucket", "prefix": "moved", "access": "full"})).json()["connection_id"]
    assert (await client.post(f"/api/connections/s3/{c}/verify", headers=auth(owner), json={"role_arn": "arn:aws:iam::999988887777:role/DatabunkAccess-x"})).status_code == 200
    job = (await client.post("/api/jobs", headers=auth(owner), json={
        "source_type": "cloud", "source_cloud_provider": "sftp", "target_type": "cloud", "cloud_provider": "s3",
        "transport": "cloud", "chunk_size": 1024 * 1024})).json()["id"]
    r = await client.post(f"/api/jobs/{job}/cloud/scan", headers=auth(owner), json={"source_connection_id": sf, "hash_missing": True})
    assert r.status_code == 200 and r.json()["files"] == 2, r.text
    assert (await client.post(f"/api/jobs/{job}/analyze", headers=auth(owner))).status_code == 200
    assert (await client.post(f"/api/jobs/{job}/approve", headers=auth(owner), json={})).status_code == 200
    assert (await client.post(f"/api/jobs/{job}/start", headers=auth(owner))).status_code == 200
    r = await client.post(f"/api/jobs/{job}/cloud/relay", headers=auth(owner), json={
        "source_connection_id": sf, "target_connection_id": c, "confirm_server_relay": True})
    assert r.status_code == 200 and r.json()["verified"] == 2 and r.json()["failed"] == 0, r.text
    assert s3.get_object(Bucket="dest-bucket", Key="moved/one.txt")["Body"].read() == b"first file"
    big = s3.get_object(Bucket="dest-bucket", Key="moved/sub/two.bin")["Body"].read()
    assert hashlib.sha256(big).hexdigest() == hashlib.sha256(bytes(range(256)) * 5000).hexdigest()
    files = [f async for f in client.database.files.find({"job_id": job})]
    assert {f["state"] for f in files} == {"verified"} and {f["verified_by"] for f in files} == {"relay_hash"}
    # A read-only S3 connection cannot be a destination.
    ro = (await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "dest-bucket"})).json()["connection_id"]
    await client.post(f"/api/connections/s3/{ro}/verify", headers=auth(owner), json={"role_arn": "arn:aws:iam::999988887777:role/DatabunkAccess-y"})
    r = await client.post(f"/api/jobs/{job}/cloud/relay", headers=auth(owner), json={
        "source_connection_id": sf, "target_connection_id": ro, "confirm_server_relay": True})
    assert r.status_code == 409
    assert await client.delete(f"/api/connections/{sf}", headers=auth(owner))


async def test_unfinished_s3_setup_cannot_be_used(client):
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="half-done")
    owner, _ = await register(client)
    cid = (await client.post("/api/connections/s3/start", headers=auth(owner), json={"bucket": "half-done"})).json()["connection_id"]
    r = await client.post("/api/cloud/health-check", headers=auth(owner), json={"provider": "s3", "connection_id": cid})
    assert r.status_code == 409 and "not finished" in r.json()["detail"]
