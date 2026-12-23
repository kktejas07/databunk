"""Dropbox connector (API v2). UNVERIFIED against the real API: tested only against a simulated server.

Needs an OAuth access token (files.content.read to read, files.content.write to write). Paths are relative to the Dropbox root.
Dropbox reports its own "content hash" (SHA-256 of each 4 MiB block, then SHA-256 of those) and not a file SHA-256, so a source
listing has no SHA-256 and a scan needs hash_missing=true. For uploads this connector computes Dropbox's content hash of the bytes
it sends and compares it with what Dropbox stored, so a corrupted upload is caught by Dropbox's own number.
"""
import hashlib
import json

import httpx

from ..cloudcopy import ProviderError, RemoteFile
from .base import check, client

API = "https://api.dropboxapi.com/2"
CONTENT = "https://content.dropboxapi.com/2"
BLOCK = 4 * 1024 * 1024


class ContentHash:
    """Dropbox content_hash, fed in order with any piece sizes."""
    def __init__(self):
        self._blocks, self._buf = hashlib.sha256(), bytearray()

    def update(self, data: bytes):
        self._buf += data
        while len(self._buf) >= BLOCK:
            self._blocks.update(hashlib.sha256(bytes(self._buf[:BLOCK])).digest())
            del self._buf[:BLOCK]

    def hexdigest(self) -> str:
        blocks = self._blocks.copy()
        if self._buf:
            blocks.update(hashlib.sha256(bytes(self._buf)).digest())
        return blocks.hexdigest()


def _arg(d: dict) -> str:
    # Header values must be ASCII: escape everything else as \uXXXX, the way Dropbox documents.
    return "".join(c if ord(c) < 128 else "\\u%04x" % ord(c) for c in json.dumps(d, ensure_ascii=False))


class Dropbox:
    name = "dropbox"

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._c = client(transport)
        self._h = {"Authorization": f"Bearer {token}"}
        self._up: dict[str, dict] = {}

    async def list_files(self):
        r = check(await self._c.post(f"{API}/files/list_folder", headers=self._h,
                                     json={"path": "", "recursive": True, "limit": 2000, "include_deleted": False}))
        while True:
            data = r.json()
            for e in data.get("entries", []):
                if e.get(".tag") == "file":
                    yield RemoteFile(e["path_display"].lstrip("/"), int(e["size"]), None, e.get("server_modified"))
            if not data.get("has_more"):
                return
            r = check(await self._c.post(f"{API}/files/list_folder/continue", headers=self._h, json={"cursor": data["cursor"]}))

    async def read(self, path: str, offset: int, length: int) -> bytes:
        r = await self._c.post(f"{CONTENT}/files/download", content=b"", headers={
            **self._h, "Dropbox-API-Arg": _arg({"path": "/" + path}), "Range": f"bytes={offset}-{offset + length - 1}"})
        return check(r, (200, 206)).content

    async def start_upload(self, path: str, size: int) -> str:
        r = check(await self._c.post(f"{CONTENT}/files/upload_session/start", content=b"", headers={
            **self._h, "Content-Type": "application/octet-stream", "Dropbox-API-Arg": _arg({"close": False})}))
        sid = r.json()["session_id"]
        self._up[sid] = {"path": "/" + path, "size": size, "sent": 0, "hash": ContentHash()}
        return sid

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._up[upload_id]
        if offset != s["sent"]:
            raise ProviderError("out-of-order upload piece")
        check(await self._c.post(f"{CONTENT}/files/upload_session/append_v2", content=data, headers={
            **self._h, "Content-Type": "application/octet-stream",
            "Dropbox-API-Arg": _arg({"cursor": {"session_id": upload_id, "offset": offset}, "close": False})}))
        s["sent"] += len(data)
        s["hash"].update(data)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._up.pop(upload_id)
        if s["sent"] != s["size"]:
            raise ProviderError("upload is missing bytes")
        r = check(await self._c.post(f"{CONTENT}/files/upload_session/finish", content=b"", headers={
            **self._h, "Content-Type": "application/octet-stream",
            "Dropbox-API-Arg": _arg({"cursor": {"session_id": upload_id, "offset": s["sent"]},
                                     "commit": {"path": s["path"], "mode": "overwrite", "autorename": False, "mute": True}})}))
        item = r.json()
        if item.get("content_hash") and item["content_hash"] != s["hash"].hexdigest():
            raise ProviderError("Dropbox stored different bytes than were sent")
        return RemoteFile(item["path_display"].lstrip("/"), int(item["size"]), None)

    async def aclose(self):
        await self._c.aclose()
