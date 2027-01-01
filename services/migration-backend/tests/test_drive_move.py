"""Rehearsal of the first real move: two simulated Google accounts, connected through the sign-in flow and moved through the
public API. The simulation follows Google's documented behaviour: tokens expire, names repeat, "/" is allowed in a name, some
files have no checksum, connections drop, accounts fill up."""
import httpx
import pytest
from urllib.parse import parse_qs, urlparse

from conftest import auth, register
from test_connectors import DriveSim, H
from test_oauth import FakeGoogle, configure

from app import background, cloudcopy
from app.connectors import base, gdrive


class Account(DriveSim):
    def __init__(self, name):
        super().__init__()
        self.name, self.serial, self.left, self.life = name, 0, 0, 10**9
        self.signed_out = False
        self.no_checksum, self.full, self.drop, self.scope = set(), False, 0, "https://www.googleapis.com/auth/drive"

    def new_token(self):
        self.serial, self.left = self.serial + 1, self.life
        return f"AT-{self.name}-{self.serial}"

    def handler(self, req):
        if self.drop and req.method == "GET":
            self.drop -= 1
            raise httpx.ReadTimeout("slow network", request=req)
        self.left -= 1
        if req.headers["authorization"] != f"Bearer AT-{self.name}-{self.serial}" or self.left < 0:
            return httpx.Response(401, json={"error": {"errors": [{"reason": "authError"}]}})
        if self.full and req.method in ("PUT", "POST"):
            return httpx.Response(403, json={"error": {"errors": [{"reason": "storageQuotaExceeded"}]}})
        req.headers["authorization"] = "Bearer tok"
        r = super().handler(req)
        if req.url.path == "/drive/v3/files" and req.method == "GET":
            data = r.json()
            for f in data["files"]:
                if f["id"] in self.no_checksum:
                    f.pop("sha256Checksum")
            return httpx.Response(200, json=data)
        return r

    def tree(self):
        """Every stored file as path -> bytes, following parents."""
        def path(i):
            it = self.items[i]
            return it["name"] if it["parents"] == ["root"] else path(it["parents"][0]) + "/" + it["name"]
        return sorted((path(i), b) for i, b in self.blobs.items())


@pytest.fixture
def google(monkeypatch):
    accounts = {"src": Account("src"), "dst": Account("dst")}

    def token(req):
        url = str(req.url)
        if url.endswith("/token"):
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            a = accounts[form.get("code") or form["refresh_token"].removeprefix("RT-")]
            if a.signed_out and "code" not in form:
                return httpx.Response(400, json={"error": "invalid_grant"})
            a.signed_out = False
            return httpx.Response(200, json={"access_token": a.new_token(), "refresh_token": f"RT-{a.name}", "scope": a.scope})
        return httpx.Response(200, json={"user": {"emailAddress": req.headers["authorization"].split("-")[1] + "@example.test"}})

    configure(monkeypatch, FakeGoogle())
    monkeypatch.setattr("app.oauth.http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(token)))
    transport = httpx.MockTransport(lambda req: accounts[req.headers["authorization"].split("-")[1]].handler(req))
    monkeypatch.setitem(cloudcopy.PROVIDERS, "google_drive", lambda t: gdrive.GoogleDrive(t, transport=transport))

    async def nosleep(_): pass
    monkeypatch.setattr(cloudcopy.asyncio, "sleep", nosleep)
    background._tasks.clear()
    return accounts


async def connect(client, owner, name, access):
    r = await client.post("/api/oauth/start", headers=auth(owner), json={"provider": "google_drive", "access": access})
    state = parse_qs(urlparse(r.json()["authorize_url"]).query)["state"][0]
    return await client.get("/api/oauth/google/callback", params={"code": name, "state": state})


async def plan(client, export=False):
    owner, _ = await register(client)
    assert (await connect(client, owner, "src", "read")).status_code == 200
    assert (await connect(client, owner, "dst", "full")).status_code == 200
    ids = {c["access"]: c["_id"] for c in (await client.get("/api/connections", headers=auth(owner))).json()}

    async def post(path, body=None):
        r = await client.post(f"/api/jobs{path}", headers=auth(owner), json=body)
        assert r.status_code in (200, 201), r.text
        return r.json()
    job = (await post("", {"source_type": "cloud", "source_cloud_provider": "google_drive", "target_type": "cloud",
                           "cloud_provider": "google_drive", "transport": "cloud", "chunk_size": 1024 * 1024}))["id"]
    scan = await post(f"/{job}/cloud/scan", {"source_connection_id": ids["read"], "hash_missing": True, "export_google_native": export})
    await post(f"/{job}/analyze")
    await post(f"/{job}/organize", {"layout": "keep", "preview": False})
    await post(f"/{job}/approve")
    await post(f"/{job}/start")
    body = {"source_connection_id": ids["read"], "target_connection_id": ids["full"], "confirm_server_relay": True, "export_google_native": export}

    async def copy():
        await post(f"/{job}/cloud/relay/background", body)
        await background.join(job)
        return (await client.get(f"/api/jobs/{job}/cloud/relay/background", headers=auth(owner))).json()

    async def report():
        return (await client.get(f"/api/jobs/{job}/report", headers=auth(owner))).json()
    return scan, copy, report


async def test_plain_drive_arrives_byte_for_byte(client, google):
    src, dst = google["src"], google["dst"]
    docs = src.add("docs")
    src.add("a.txt", data=b"hello")
    src.add("big.bin", docs, data=bytes(range(256)) * 9000)
    scan, copy, report = await plan(client)
    assert scan["files"] == 2 and scan["left_out"] == []
    assert (await copy())["status"] == "done"
    assert dst.tree() == src.tree()
    r = await report()
    assert r["job"]["status"] == "completed" and r["verification"] == {"verified_files": 2, "hash_mismatches": 0} and r["audit"]["ok"]


async def test_access_tokens_that_expire_during_the_run_are_renewed(client, google):
    src, dst = google["src"], google["dst"]
    for i in range(12):
        src.add(f"f{i}.txt", data=b"x%d" % i)
    src.life = dst.life = 7                                   # far fewer calls than one batch needs
    _, copy, _ = await plan(client)
    s = await copy()
    assert (s["status"], s["verified"], s["failed"]) == ("done", 12, 0) and dst.tree() == src.tree()


async def test_same_names_slashes_and_missing_checksums_all_arrive(client, google):
    src, dst = google["src"], google["dst"]
    src.add("scan.pdf", data=b"first")
    src.add("scan.pdf", data=b"second")
    one, two = src.add("Photos"), src.add("Photos")
    src.add("x.jpg", one, data=b"one")
    src.add("y.jpg", two, data=b"two")
    src.add("Invoice 01/02.txt", data=b"slash")
    src.no_checksum.add(src.add("old.bin", data=b"no checksum"))
    scan, copy, _ = await plan(client)
    assert scan["files"] == 6 and scan["left_out"] == []
    assert (await copy())["status"] == "done"
    assert dst.tree() == [("Invoice 01_02.txt", b"slash"), ("Photos (2)/y.jpg", b"two"), ("Photos/x.jpg", b"one"), ("old.bin", b"no checksum"),
                          ("scan (2).pdf", b"second"), ("scan.pdf", b"first")]


async def test_docs_can_be_converted_next_to_real_word_files(client, google):
    src, dst = google["src"], google["dst"]
    src.exports[src.add("Plan", mime="application/vnd.google-apps.document")] = b"DOCX-from-google"
    src.add("Letter.docx", data=b"a real word file")
    _, copy, _ = await plan(client, export=True)
    assert (await copy())["failed"] == 0
    assert dst.tree() == [("Letter.docx", b"a real word file"), ("Plan.docx", b"DOCX-from-google")]


async def test_what_cannot_move_is_listed_in_the_plan_and_the_report(client, google):
    src = google["src"]
    src.add("Budget", mime="application/vnd.google-apps.spreadsheet")
    src.add("a.txt", data=b"hello")
    folder = src.add("d" * 200)
    for _ in range(5):
        folder = src.add("d" * 200, folder)
    src.add("deep.txt", folder, data=b"too deep")
    scan, copy, report = await plan(client)
    assert scan["files"] == 1 and {x["reason"]: x["files"] for x in scan["left_out"]} == {
        cloudcopy.LEFT_OUT["native"]: 1, cloudcopy.LEFT_OUT["path_too_long"]: 1}
    assert (await copy())["status"] == "done"
    r = await report()
    assert r["left_out"] == scan["left_out"] and any("2 items could not be moved" in x for x in r["recommendations"])
    from app.report import render_html
    assert "Budget" in render_html(r)


async def test_a_dropped_connection_is_retried(client, google):
    google["src"].add("a.txt", data=b"hello")
    _, copy, _ = await plan(client)
    google["src"].drop = 2
    assert (await copy())["status"] == "done"
    google["src"].drop = 99
    with pytest.raises(cloudcopy.ProviderError):
        await gdrive.GoogleDrive("AT-src-1", transport=httpx.MockTransport(google["src"].handler)).read("a.txt", 0, 1)


async def test_full_destination_stops_with_a_reason_and_can_be_continued(client, google):
    src, dst = google["src"], google["dst"]
    src.add("a.txt", data=b"hello")
    _, copy, _ = await plan(client)
    dst.full = True
    s = await copy()
    assert s["status"] == "failed" and "full" in s["error"] and s["failed"] == 0
    dst.full = False
    assert (await copy())["status"] == "done" and dst.tree() == src.tree()


async def test_weekly_sign_in_expiry_stops_the_move_and_connecting_again_continues_it(client, google):
    src, dst = google["src"], google["dst"]
    for i in range(6):
        src.add(f"f{i}.txt", data=b"x%d" % i)
    _, copy, _ = await plan(client)
    src.life, src.left, src.signed_out = 3, 3, True          # Google ends the sign-in part-way
    owner = (await client.post("/api/auth/login", json={"email": "owner@acme.test", "password": "correct-horse-battery"})).json()["access_token"]

    async def connections():
        return {c["_id"]: c["status"] for c in (await client.get("/api/connections", headers=auth(owner))).json()}
    before = await connections()
    with pytest.raises(AssertionError, match="connected again"):
        await copy()
    assert sorted((await connections()).values()) == ["connected", "needs_reconnect"]
    src.life = 10**9
    assert (await connect(client, owner, "src", "read")).status_code == 200
    assert await connections() == before                     # the same two connections, both working
    assert (await copy())["status"] == "done" and dst.tree() == src.tree()


async def test_unticked_drive_permission_is_explained(client, google):
    owner, _ = await register(client)
    google["src"].scope = "openid"
    r = await connect(client, owner, "src", "read")
    assert r.status_code == 400 and "not ticked" in r.text
    google["src"].scope = "https://www.googleapis.com/auth/drive.readonly"
    assert (await connect(client, owner, "src", "full")).status_code == 400            # read-only is not enough to write
    assert (await connect(client, owner, "src", "read")).status_code == 200


def test_waits_match_the_limit_that_was_hit():
    def wait(status, reason, **headers):
        with pytest.raises(cloudcopy.QuotaExceeded) as e:
            base.check(httpx.Response(status, json={"error": {"errors": [{"reason": reason}]}}, headers=headers))
        return e.value.retry_after_seconds
    assert wait(403, "userRateLimitExceeded") == 60 and wait(429, "rateLimitExceeded") == 60
    assert wait(403, "dailyLimitExceeded") == 3600 and wait(429, "rateLimitExceeded", **{"Retry-After": "5"}) == 5


async def test_files_that_are_already_in_the_new_drive_are_not_copied_twice(client, google):
    src, dst = google["src"], google["dst"]
    for sim in (src, dst):
        docs = sim.add("docs")
        sim.add("same.txt", docs, data=b"identical")
    src.add("changed.txt", docs, data=b"new text")
    dst.add("changed.txt", docs, data=b"old text")
    _, copy, report = await plan(client)
    s = await copy()
    assert (s["status"], s["verified"], s["failed"]) == ("done", 2, 0)
    # The identical file stays single; a different file with the same name is added next to it, never replaced.
    assert dst.tree() == [("docs/changed.txt", b"new text"), ("docs/changed.txt", b"old text"), ("docs/same.txt", b"identical")]
