import hashlib
import json

import httpx
import pytest

from app.cloudcopy import ProviderError
from app.connectors.dropbox import ContentHash, Dropbox


def dbx_hash(data: bytes) -> str:
    blocks = b"".join(hashlib.sha256(data[i:i + 4 * 1024 * 1024]).digest() for i in range(0, len(data), 4 * 1024 * 1024))
    return hashlib.sha256(blocks).hexdigest()


def test_content_hash_matches_dropbox_definition_for_any_piece_size():
    data = bytes(range(256)) * 50000        # 12.8 MB, three blocks
    for piece in (1000, 4 * 1024 * 1024, 5_000_001):
        h = ContentHash()
        for i in range(0, len(data), piece):
            h.update(data[i:i + piece])
        assert h.hexdigest() == dbx_hash(data)
    assert ContentHash().hexdigest() == hashlib.sha256(b"").hexdigest()


class FakeDropbox:
    def __init__(self, files=None, corrupt=False):
        self.files, self.sessions, self.stored, self.corrupt = files or {}, {}, {}, corrupt

    def handler(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer TOKEN"
        url = str(req.url)
        if url.endswith("/files/list_folder"):
            names = sorted(self.files)
            ents = [{".tag": "file", "path_display": "/" + n, "size": len(self.files[n]), "server_modified": "2025-01-01T00:00:00Z"} for n in names[:2]]
            return httpx.Response(200, json={"entries": ents + [{".tag": "folder", "path_display": "/x"}], "has_more": len(names) > 2, "cursor": "c1"})
        if url.endswith("/files/list_folder/continue"):
            names = sorted(self.files)[2:]
            return httpx.Response(200, json={"entries": [{".tag": "file", "path_display": "/" + n, "size": len(self.files[n])} for n in names], "has_more": False})
        if url.endswith("/files/download"):
            arg = json.loads(req.headers["dropbox-api-arg"])
            lo, hi = req.headers["range"].removeprefix("bytes=").split("-")
            return httpx.Response(206, content=self.files[arg["path"].lstrip("/")][int(lo):int(hi) + 1])
        if url.endswith("/upload_session/start"):
            self.sessions["S1"] = bytearray()
            return httpx.Response(200, json={"session_id": "S1"})
        arg = json.loads(req.headers["dropbox-api-arg"])
        if url.endswith("/upload_session/append_v2"):
            assert arg["cursor"]["offset"] == len(self.sessions["S1"])
            self.sessions["S1"] += req.content
            return httpx.Response(200, json={})
        if url.endswith("/upload_session/finish"):
            data = bytes(self.sessions["S1"])
            self.stored[arg["commit"]["path"]] = data
            h = dbx_hash(data if not self.corrupt else data + b"x")
            return httpx.Response(200, json={"path_display": arg["commit"]["path"], "size": len(data), "content_hash": h})
        return httpx.Response(404)


async def test_list_read_and_upload_round_trip():
    fake = FakeDropbox({"a/one.txt": b"hello", "b.txt": b"world!", "z/Ünï.txt": b"x"})
    d = Dropbox("TOKEN", httpx.MockTransport(fake.handler))
    listed = [f async for f in d.list_files()]
    assert [(f.path, f.size, f.sha256) for f in listed] == [("a/one.txt", 5, None), ("b.txt", 6, None), ("z/Ünï.txt", 1, None)]
    assert await d.read("b.txt", 1, 3) == b"orl"
    assert await d.read("z/Ünï.txt", 0, 1) == b"x"
    up = await d.start_upload("new/dir/f.bin", 9)
    await d.put(up, 0, b"abcde")
    await d.put(up, 5, b"fghi")
    done = await d.finish_upload(up)
    assert fake.stored["/new/dir/f.bin"] == b"abcdefghi" and done.size == 9
    with pytest.raises(ProviderError):
        await d.put(await d.start_upload("o.bin", 4), 2, b"zz")


async def test_a_corrupted_upload_is_caught_by_dropbox_hash():
    d = Dropbox("TOKEN", httpx.MockTransport(FakeDropbox(corrupt=True).handler))
    up = await d.start_upload("f.bin", 3)
    await d.put(up, 0, b"abc")
    with pytest.raises(ProviderError, match="different bytes"):
        await d.finish_upload(up)


async def test_short_upload_is_refused():
    d = Dropbox("TOKEN", httpx.MockTransport(FakeDropbox().handler))
    up = await d.start_upload("f.bin", 10)
    await d.put(up, 0, b"abc")
    with pytest.raises(ProviderError, match="missing"):
        await d.finish_upload(up)


async def test_names_with_emoji_and_control_characters_arrive_unchanged():
    name = "Trip 😀/नमस्ते \x7f \"é\".txt"
    fake = FakeDropbox({name: b"hi"})
    d = Dropbox("TOKEN", httpx.MockTransport(fake.handler))
    assert await d.read(name, 0, 2) == b"hi"
    up = await d.start_upload(name, 2)
    await d.put(up, 0, b"hi")
    assert (await d.finish_upload(up)).path == name and fake.stored == {"/" + name: b"hi"}
