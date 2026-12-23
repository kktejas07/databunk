"""WebDAV connector (Nextcloud, ownCloud, many NAS boxes, and others). UNVERIFIED against real servers: tested against a mock.

Credential string is JSON: url (the WebDAV root), username, password. Plain WebDAV has no way to send a file in pieces, so each
upload is collected in a temporary file on this server and sent in one PUT when complete (the file is never held in memory).
WebDAV usually reports no SHA-256, so a scan needs hash_missing=true and verification is by the hash of the bytes sent.
"""
import json
import tempfile
from urllib.parse import quote, unquote, urlparse

import httpx
from defusedxml import ElementTree as ET

from ..cloudcopy import ProviderError, RemoteFile
from .base import check, client

DAV = "{DAV:}"
PROPFIND = '<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:getcontentlength/><d:getlastmodified/><d:resourcetype/></d:prop></d:propfind>'


class WebDAV:
    name = "webdav"

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        cfg = json.loads(token)
        self.root = cfg["url"].rstrip("/")
        self._root_path = urlparse(self.root).path.rstrip("/")
        self._c = client(transport)
        self._auth = httpx.BasicAuth(cfg["username"], cfg["password"])
        self._up: dict[str, dict] = {}
        self._n = 0

    def _url(self, rel: str) -> str:
        return self.root + "/" + "/".join(quote(p) for p in rel.split("/") if p) if rel else self.root

    async def _req(self, method: str, url: str, **kw):
        return await self._c.request(method, url, auth=self._auth, **kw)

    async def list_files(self):
        stack = [""]
        while stack:
            rel = stack.pop()
            r = check(await self._req("PROPFIND", self._url(rel) + "/", headers={"Depth": "1", "Content-Type": "application/xml"},
                                      content=PROPFIND), (207,))
            try:
                tree = ET.fromstring(r.content)
            except Exception:
                raise ProviderError("The WebDAV server sent a reply that could not be read")
            for resp in tree.iter(DAV + "response"):
                href = unquote(urlparse(resp.findtext(DAV + "href") or "").path)
                name = href[len(self._root_path):].strip("/") if href.startswith(self._root_path) else href.strip("/")
                if name == rel or not name:
                    continue
                prop = resp.find(f"{DAV}propstat/{DAV}prop")
                if prop is None:
                    continue
                if prop.find(f"{DAV}resourcetype/{DAV}collection") is not None:
                    stack.append(name)
                else:
                    size = int(prop.findtext(DAV + "getcontentlength") or 0)
                    yield RemoteFile(name, size, None, prop.findtext(DAV + "getlastmodified"))

    async def read(self, path: str, offset: int, length: int) -> bytes:
        r = await self._req("GET", self._url(path), headers={"Range": f"bytes={offset}-{offset + length - 1}"})
        if r.status_code == 200:                      # server ignored Range: take the slice ourselves
            return r.content[offset:offset + length]
        return check(r, (206,)).content

    async def _mkcols(self, rel_dir: str):
        built = ""
        for part in [p for p in rel_dir.split("/") if p]:
            built = f"{built}/{part}" if built else part
            r = await self._req("MKCOL", self._url(built))
            if r.status_code not in (201, 405):        # 405 = already exists
                check(r, (201,))

    async def start_upload(self, path: str, size: int) -> str:
        await self._mkcols(path.rsplit("/", 1)[0] if "/" in path else "")
        self._n += 1
        uid = f"dav-{self._n}"
        self._up[uid] = {"path": path, "size": size, "sent": 0, "tmp": tempfile.TemporaryFile()}
        return uid

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._up[upload_id]
        if offset != s["sent"]:
            raise ProviderError("out-of-order upload piece")
        s["tmp"].write(data)
        s["sent"] += len(data)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._up.pop(upload_id)
        try:
            if s["sent"] != s["size"]:
                raise ProviderError("upload is missing bytes")
            s["tmp"].seek(0)

            async def body():
                while chunk := s["tmp"].read(1024 * 1024):
                    yield chunk
            check(await self._req("PUT", self._url(s["path"]), content=body(), headers={"Content-Length": str(s["size"])}), (200, 201, 204))
        finally:
            s["tmp"].close()
        return RemoteFile(s["path"], s["size"], None)

    async def aclose(self):
        for s in self._up.values():
            s["tmp"].close()
        await self._c.aclose()
