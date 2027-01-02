"""OneDrive connector (Microsoft Graph). UNVERIFIED against the real API: tested only against a simulated server.

Needs an OAuth access token with Files.ReadWrite.All. Paths are relative to the drive root.
OneDrive upload pieces must be multiples of 320 KiB except the last, so pieces are buffered here.
Personal OneDrive may not report SHA-256; then the copier verifies against the hash of the bytes it sent.
"""
from urllib.parse import quote

import httpx

from ..cloudcopy import ProviderError, RemoteFile
from .base import check, client

GRAPH = "https://graph.microsoft.com/v1.0"
UNIT = 320 * 1024
PIECE = UNIT * 32               # 10 MiB per request, a multiple of 320 KiB


def _p(path: str) -> str:
    return quote(path, safe="/")


class OneDrive:
    name = "onedrive"

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._c = client(transport)
        self._h = {"Authorization": f"Bearer {token}"}
        self._sessions: dict[str, dict] = {}

    async def list_files(self):
        stack = [("", f"{GRAPH}/me/drive/root/children?$top=200&$select=id,name,size,file,folder,lastModifiedDateTime")]
        while stack:
            prefix, url = stack.pop()
            while url:
                data = check(await self._c.get(url, headers=self._h)).json()
                seen = set()
                for it in data.get("value", []):
                    path = f"{prefix}{it['name']}"
                    if path in seen:
                        continue
                    seen.add(path)
                    if "folder" in it:
                        stack.append((path + "/", f"{GRAPH}/me/drive/items/{it['id']}/children?$top=200"
                                                  "&$select=id,name,size,file,folder,lastModifiedDateTime"))
                    elif "file" in it:
                        h = (it["file"].get("hashes") or {}).get("sha256Hash")
                        yield RemoteFile(path, int(it["size"]), h.lower() if h else None,
                                         it.get("lastModifiedDateTime"), it["file"].get("mimeType"))
                url = data.get("@odata.nextLink")

    async def read(self, path: str, offset: int, length: int) -> bytes:
        # /content answers with a redirect to a pre-authenticated URL; that URL must NOT receive our token.
        r = await self._c.get(f"{GRAPH}/me/drive/root:/{_p(path)}:/content", headers=self._h)
        if r.status_code in (301, 302, 303, 307, 308):
            r = await self._c.get(r.headers["Location"], headers={"Range": f"bytes={offset}-{offset + length - 1}"})
        else:
            r = await self._c.get(f"{GRAPH}/me/drive/root:/{_p(path)}:/content",
                                  headers={**self._h, "Range": f"bytes={offset}-{offset + length - 1}"})
        return check(r, (200, 206)).content

    async def start_upload(self, path: str, size: int) -> str:
        if size == 0:                                # an upload session has no piece to send for an empty file, so it would never be made
            key = f"empty:{path}"
            self._sessions[key] = {"size": 0, "buf": bytearray(), "sent": 0, "result": None, "path": path}
            return key
        r = check(await self._c.post(f"{GRAPH}/me/drive/root:/{_p(path)}:/createUploadSession", headers=self._h,
                                     json={"item": {"@microsoft.graph.conflictBehavior": "replace"}}))
        url = r.json().get("uploadUrl")
        if not url:
            raise ProviderError("OneDrive returned no upload URL")
        self._sessions[url] = {"size": size, "buf": bytearray(), "sent": 0, "result": None}
        return url

    async def _send(self, url: str, s: dict, data: bytes):
        start = s["sent"]
        # The upload URL is pre-authenticated: do not add our Authorization header.
        r = await self._c.put(url, content=data, headers={
            "Content-Range": f"bytes {start}-{start + len(data) - 1}/{s['size']}"})
        check(r, (200, 201, 202))
        s["sent"] += len(data)
        if r.status_code in (200, 201):
            s["result"] = r.json()

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._sessions[upload_id]
        if offset != s["sent"] + len(s["buf"]):
            raise ProviderError("out-of-order upload piece")
        s["buf"] += data
        while len(s["buf"]) >= PIECE and s["sent"] + PIECE < s["size"]:
            piece, s["buf"] = bytes(s["buf"][:PIECE]), s["buf"][PIECE:]
            await self._send(upload_id, s, piece)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._sessions.pop(upload_id)
        if s["sent"] + len(s["buf"]) != s["size"]:
            raise ProviderError("upload is missing bytes")
        # Everything left (final piece, possibly larger than one PIECE) goes in pieces; only the last is not a 320 KiB multiple.
        buf = bytes(s["buf"])
        while len(buf) > PIECE:
            await self._send(upload_id, s, buf[:PIECE])
            buf = buf[PIECE:]
        if buf:
            await self._send(upload_id, s, buf)
        if "path" in s:
            r = await self._c.put(f"{GRAPH}/me/drive/root:/{_p(s['path'])}:/content", content=b"", headers={**self._h, "Content-Type": "application/octet-stream"})
            s["result"] = check(r, (200, 201)).json()
        item = s["result"]
        if not item:
            raise ProviderError("OneDrive did not confirm the upload")
        h = (item.get("file", {}).get("hashes") or {}).get("sha256Hash")
        return RemoteFile(item["name"], int(item["size"]), h.lower() if h else None)

    async def aclose(self):
        await self._c.aclose()
