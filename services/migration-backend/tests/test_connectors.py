"""Connectors against small simulated servers. This proves our request/response handling matches the documented API shapes,
NOT that the real Google or Microsoft services behave this way."""
import hashlib
import json

import httpx
import pytest

from app.cloudcopy import ProviderError, QuotaExceeded
from app.connectors.gdrive import FOLDER, GoogleDrive
from app.connectors.onedrive import OneDrive

H = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731


class DriveSim:
    def __init__(self):
        self.items = {"root": {"id": "root", "name": "", "mimeType": FOLDER, "parents": []}}
        self.blobs, self.sessions, self.n, self.ranges, self.quota = {}, {}, 0, [], False
        self.exports, self.export_calls = {}, 0

    def add(self, name, parent="root", data=None, mime=None):
        self.n += 1
        i = f"id{self.n}"
        self.items[i] = {"id": i, "name": name, "parents": [parent], "mimeType": mime or (FOLDER if data is None else "text/plain")}
        if data is not None:
            self.blobs[i] = data
        return i

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer tok"
        u, q = req.url, dict(req.url.params)
        if self.quota and req.method == "PUT":
            return httpx.Response(403, json={"error": {"errors": [{"reason": "dailyLimitExceeded"}]}})
        if u.path == "/drive/v3/files" and req.method == "GET":
            qs = q["q"]
            kids = [i for i in self.items.values() if f"'{i['parents'][0] if i['parents'] else ''}'" in qs and i["id"] != "root"]
            if "name='" in qs:
                name = qs.split("name='")[1].split("'")[0].replace("\\'", "'")
                kids = [k for k in kids if k["name"] == name]
            if "mimeType='" in qs:
                want = qs.split("mimeType='")[1].split("'")[0]
                kids = [k for k in kids if k["mimeType"] == want]
            out = []
            for k in kids:
                d = {"id": k["id"], "name": k["name"], "mimeType": k["mimeType"]}
                if k["id"] in self.blobs:
                    d.update(size=str(len(self.blobs[k["id"]])), sha256Checksum=H(self.blobs[k["id"]]))
                out.append(d)
            return httpx.Response(200, json={"files": out})
        if u.path.endswith("/export"):
            self.export_calls += 1
            fid = u.path.split("/")[-2]
            if fid not in self.exports:
                return httpx.Response(403, json={"error": {"errors": [{"reason": "exportSizeLimitExceeded"}]}})
            return httpx.Response(200, content=self.exports[fid])
        if u.path.startswith("/drive/v3/files/") and q.get("alt") == "media":
            data = self.blobs[u.path.rsplit("/", 1)[1]]
            a, b = req.headers["range"].split("=")[1].split("-")
            self.ranges.append((int(a), int(b)))
            return httpx.Response(206, content=data[int(a):int(b) + 1])
        if u.path.startswith("/drive/v3/files/"):
            i = u.path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"id": i, "size": str(len(self.blobs[i])), "sha256Checksum": H(self.blobs[i])})
        if u.path == "/drive/v3/files" and req.method == "POST":
            b = json.loads(req.content)
            return httpx.Response(200, json={"id": self.add(b["name"], b["parents"][0])})
        if u.path == "/upload/drive/v3/files":
            b = json.loads(req.content)
            sid = f"https://upload.example/s{len(self.sessions)}"
            self.sessions[sid] = {"meta": b, "data": bytearray(), "total": int(req.headers["x-upload-content-length"])}
            return httpx.Response(200, headers={"Location": sid})
        if req.method == "PUT":
            s = self.sessions[str(u)]
            a = int(req.headers["content-range"].split(" ")[1].split("-")[0])
            assert a == len(s["data"])
            if len(req.content) % (256 * 1024) and len(s["data"]) + len(req.content) < s["total"]:
                return httpx.Response(400)
            s["data"] += req.content
            if len(s["data"]) < s["total"]:
                return httpx.Response(308)
            i = self.add(s["meta"]["name"], s["meta"]["parents"][0], bytes(s["data"]))
            return httpx.Response(200, json={"id": i, "size": str(len(s["data"]))})
        return httpx.Response(404)


def drive(sim):
    return GoogleDrive("tok", transport=httpx.MockTransport(sim.handler))


async def test_gdrive_native_files_are_exported_only_when_asked_and_chunk_reads_do_not_re_export():
    sim = DriveSim()
    docs = sim.add("docs")
    doc = sim.add("Plan", docs, mime="application/vnd.google-apps.document")
    sheet = sim.add("Budget", mime="application/vnd.google-apps.spreadsheet")
    huge = sim.add("Huge", mime="application/vnd.google-apps.presentation")
    sim.add("a.txt", data=b"hello")
    sim.exports[doc], sim.exports[sheet] = b"DOCX" * 1000, b"XLSX-bytes"       # the presentation is "too large" (no export)
    off = drive(sim)
    assert {f.path async for f in off.list_files()} == {"a.txt"} and off.skipped_native == 3 and sim.export_calls == 0
    on = drive(sim)
    on.export_native = True
    files = {f.path: f async for f in on.list_files()}
    assert set(files) == {"a.txt", "docs/Plan.docx", "Budget.xlsx"} and on.skipped_native == 1
    assert files["docs/Plan.docx"].size == 4000 and files["docs/Plan.docx"].sha256 is None and files["Budget.xlsx"].mime.endswith("spreadsheetml.sheet")
    before = sim.export_calls
    assert await on.read("docs/Plan.docx", 0, 3000) == (b"DOCX" * 1000)[:3000]
    assert await on.read("docs/Plan.docx", 3000, 1000) == (b"DOCX" * 1000)[3000:]
    assert sim.export_calls == before                                           # served from the one cached export
    fresh = drive(sim)                                                          # the copy run: a new instance that never listed
    fresh.export_native = True
    assert await fresh.read("docs/Plan.docx", 0, 4) == b"DOCX" and await fresh.read("a.txt", 0, 5) == b"hello"
    with pytest.raises(ProviderError):
        await fresh.read("docs/Missing.docx", 0, 4)


async def test_gdrive_list_read_and_upload_roundtrip():
    sim = DriveSim()
    docs = sim.add("docs")
    big = bytes(range(256)) * 5000                                   # ~1.2 MB, not a multiple of 256 KiB
    sim.add("a.txt", data=b"hello")
    sim.add("big.bin", docs, data=big)
    sim.add("Native", mime="application/vnd.google-apps.document", data=None)
    sim.items[f"id{sim.n}"]["mimeType"] = "application/vnd.google-apps.document"
    g = drive(sim)
    files = {f.path: f async for f in g.list_files()}
    assert set(files) == {"a.txt", "docs/big.bin"} and files["docs/big.bin"].sha256 == H(big) and g.skipped_native == 1

    fresh = drive(sim)                                               # a new instance must resolve paths by itself
    assert await fresh.read("docs/big.bin", 1000, 500) == big[1000:1500] and sim.ranges[-1] == (1000, 1499)

    up = drive(sim)
    uid = await up.start_upload("new/deep/copy.bin", len(big))
    for off in range(0, len(big), 300_000):                          # awkward piece sizes on purpose
        await up.put(uid, off, big[off:off + 300_000])
    r = await up.finish_upload(uid)
    assert r.size == len(big) and r.sha256 == H(big)


async def test_gdrive_quota_and_errors_map_correctly():
    sim = DriveSim()
    g = drive(sim)
    uid = await g.start_upload("x.bin", 1_000_000)
    sim.quota = True
    with pytest.raises(QuotaExceeded):
        await g.put(uid, 0, b"a" * 300_000)
    sim.quota = False
    with pytest.raises(ProviderError):
        await drive(sim).read("missing.txt", 0, 1)                   # 404 is not retried forever, becomes a clear failure


class GraphSim:
    def __init__(self):
        self.files, self.sessions, self.requests = {}, {}, []

    def handler(self, req: httpx.Request) -> httpx.Response:
        u, p = req.url, req.url.path
        self.requests.append((req.method, str(u).split("?")[0], "authorization" in req.headers))
        if u.host == "graph.microsoft.com":
            assert req.headers["authorization"] == "Bearer tok"
        if p.endswith("/root/children"):
            items = [{"id": "f1", "name": "docs", "size": 0, "folder": {}}]
            items += [{"id": "x" + n, "name": n, "size": len(d), "file": {"hashes": {"sha256Hash": H(d).upper()}}}
                      for n, d in self.files.items() if "/" not in n]
            return httpx.Response(200, json={"value": items, "@odata.nextLink": "https://graph.microsoft.com/v1.0/page2"})
        if p.endswith("/page2"):
            return httpx.Response(200, json={"value": [{"id": "z", "name": "nohash.bin", "size": 3, "file": {}}]})
        if "/items/f1/children" in p:
            return httpx.Response(200, json={"value": [{"id": "g", "name": "deep.txt", "size": 4, "file": {"hashes": {}}}]})
        if p.endswith(":/content"):
            name = p.split("root:/")[1][:-len(":/content")]
            if req.method == "PUT":
                self.files[name] = req.content
                return httpx.Response(201, json={"name": name.split("/")[-1], "size": len(req.content), "file": {"hashes": {"sha256Hash": H(req.content).upper()}}})
            if "range" not in req.headers:
                return httpx.Response(302, headers={"Location": "https://download.example/blob/" + name})
        if u.host == "download.example":
            d = self.files[p.split("/blob/")[1]]
            a, b = req.headers["range"].split("=")[1].split("-")
            return httpx.Response(206, content=d[int(a):int(b) + 1])
        if p.endswith("/createUploadSession"):
            name = p.split("root:/")[1][:-len(":/createUploadSession")]
            url = f"https://upload.example/{len(self.sessions)}"
            self.sessions[url] = {"name": name, "data": bytearray()}
            return httpx.Response(200, json={"uploadUrl": url})
        if u.host == "upload.example":
            s = self.sessions[str(u)]
            rng = req.headers["content-range"]
            start, total = int(rng.split(" ")[1].split("-")[0]), int(rng.split("/")[1])
            assert start == len(s["data"])
            last = start + len(req.content) == total
            if not last:
                assert len(req.content) % (320 * 1024) == 0
            s["data"] += req.content
            if not last:
                return httpx.Response(202, json={})
            self.files[s["name"]] = bytes(s["data"])
            return httpx.Response(201, json={"name": s["name"].split("/")[-1], "size": total,
                                             "file": {"hashes": {"sha256Hash": H(bytes(s["data"])).upper()}}})
        return httpx.Response(404)


async def test_onedrive_list_read_and_upload_roundtrip():
    sim = GraphSim()
    sim.files["a.txt"] = b"hello world"
    sim.files["nohash.bin"] = b"abc"
    o = OneDrive("tok", transport=httpx.MockTransport(sim.handler))
    files = {f.path: f async for f in o.list_files()}
    assert set(files) == {"a.txt", "nohash.bin", "docs/deep.txt"}
    assert files["a.txt"].sha256 == H(b"hello world") and files["nohash.bin"].sha256 is None

    assert await o.read("a.txt", 6, 5) == b"world"
    # the pre-authenticated download URL must never receive our bearer token
    assert all(not auth for m, url, auth in sim.requests if "download.example" in url)

    big = bytes(range(256)) * 60_000                                 # ~15 MB: forces several pieces
    up = OneDrive("tok", transport=httpx.MockTransport(sim.handler))
    uid = await up.start_upload("my folder/big file.bin", len(big))
    for off in range(0, len(big), 1_048_576):
        await up.put(uid, off, big[off:off + 1_048_576])
    r = await up.finish_upload(uid)
    assert r.size == len(big) and r.sha256 == H(big) and sim.files["my folder/big file.bin"] == big
    assert all(not auth for m, url, auth in sim.requests if "upload.example" in url)

    r = await up.finish_upload(await up.start_upload("my folder/empty.txt", 0))
    assert r.size == 0 and sim.files["my folder/empty.txt"] == b""
