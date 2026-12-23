import json

import httpx
import pytest

from app.cloudcopy import ProviderError
from app.connectors.webdav import WebDAV

NS = '<d:multistatus xmlns:d="DAV:">{}</d:multistatus>'


def entry(href, size=None):
    pt = "<d:resourcetype><d:collection/></d:resourcetype>" if size is None else f"<d:resourcetype/><d:getcontentlength>{size}</d:getcontentlength><d:getlastmodified>Mon, 01 Jan 2024 00:00:00 GMT</d:getlastmodified>"
    return f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{pt}</d:prop></d:propstat></d:response>"


class Fake:
    def __init__(self):
        self.files = {"/dav/a b.txt": b"hello", "/dav/sub/c.txt": b"cc"}
        self.dirs = {"/dav", "/dav/sub"}
        self.puts, self.ignore_range = {}, False

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"].startswith("Basic ")
        path = req.url.path.rstrip("/")
        from urllib.parse import unquote
        path = unquote(path)
        if req.method == "PROPFIND":
            kids = [entry(path + "/")] + [entry(d + "/") for d in self.dirs if d != path and d.rsplit("/", 1)[0] == path]
            kids += [entry(f.replace(" ", "%20"), len(b)) for f, b in self.files.items() if f.rsplit("/", 1)[0] == path]
            return httpx.Response(207, content=NS.format("".join(kids)).encode())
        if req.method == "GET":
            body = self.files[path]
            if self.ignore_range:
                return httpx.Response(200, content=body)
            lo, hi = req.headers["range"].removeprefix("bytes=").split("-")
            return httpx.Response(206, content=body[int(lo):int(hi) + 1])
        if req.method == "MKCOL":
            if path in self.dirs:
                return httpx.Response(405)
            self.dirs.add(path)
            return httpx.Response(201)
        if req.method == "PUT":
            self.puts[path] = req.content
            return httpx.Response(201)
        return httpx.Response(404)


def mk(fake):
    return WebDAV(json.dumps({"url": "https://dav.test/dav", "username": "u", "password": "p"}), httpx.MockTransport(fake.handler))


async def test_list_recursive_with_encoded_names_and_read():
    f = Fake()
    d = mk(f)
    got = {x.path: x.size for x in [x async for x in d.list_files()]}
    assert got == {"a b.txt": 5, "sub/c.txt": 2}
    assert await d.read("a b.txt", 1, 3) == b"ell"
    f.ignore_range = True
    assert await d.read("a b.txt", 1, 3) == b"ell"


async def test_upload_creates_folders_and_puts_whole_file():
    f = Fake()
    d = mk(f)
    up = await d.start_upload("new/deep/x.bin", 6)
    await d.put(up, 0, b"abc")
    await d.put(up, 3, b"def")
    await d.finish_upload(up)
    assert {"/dav/new", "/dav/new/deep"} <= f.dirs and f.puts["/dav/new/deep/x.bin"] == b"abcdef"


async def test_short_upload_is_refused_and_nothing_sent():
    f = Fake()
    d = mk(f)
    up = await d.start_upload("x.bin", 9)
    await d.put(up, 0, b"abc")
    with pytest.raises(ProviderError, match="missing"):
        await d.finish_upload(up)
    assert not f.puts
