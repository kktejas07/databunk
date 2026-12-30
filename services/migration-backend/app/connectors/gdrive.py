"""Google Drive connector (Drive API v3). UNVERIFIED against the real API: tested only against a simulated server.

Needs an OAuth access token with scope https://www.googleapis.com/auth/drive (read the source, write the target).
Google-native files (Docs, Sheets, Slides) have no size or hash and cannot be downloaded as-is: they are skipped, unless
`export_native` is switched on (opt-in, UNVERIFIED), which converts them to .docx / .xlsx / .pptx (Google caps an export at 10 MB).
An exported copy is a conversion, not the original, and Google may produce slightly different bytes on each export; the copier's
size and checksum checks then fail that file loudly instead of passing it.
Drive allows two items with one name in a folder, and "/" inside a name. Both get a usable path here ("a (2).txt", "A_B") and the
file id travels with the listing (RemoteFile.ref), so the copy run reads exactly the file that was listed.
"""
import httpx

from ..cloudcopy import ProviderError, RemoteFile
from .base import check, client

API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
EXPORTS = {
    "application/vnd.google-apps.document": (".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "application/vnd.google-apps.spreadsheet": (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "application/vnd.google-apps.presentation": (".pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
CHUNK_UNIT = 256 * 1024          # Drive wants non-final upload pieces in multiples of 256 KiB


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


class GoogleDrive:
    name = "google_drive"

    def __init__(self, token: str, transport: httpx.AsyncBaseTransport | None = None):
        self._c = client(transport)
        self._h = {"Authorization": f"Bearer {token}"}
        self._ids: dict[str, str] = {}              # path -> file/folder id
        self._ids[""] = "root"
        self._sessions: dict[str, dict] = {}
        self.skipped_native = 0
        self.skipped_names: list[str] = []
        self.export_native = False
        self._native: dict[str, tuple[str, str]] = {}      # exported path -> (file id, export mime type)
        self._cache: tuple[str, bytes] | None = None       # the one export held in memory, so chunked reads do not re-export

    async def _get(self, url, **kw):
        return check(await self._c.get(url, headers=self._h, **kw))

    def use_ref(self, path: str, ref: str) -> None:
        mime, _, fid = ref.rpartition("|")
        if mime:
            self._native[path] = (fid, mime)
        else:
            self._ids[path] = fid

    def _skip_native(self, path: str) -> None:
        self.skipped_native += 1
        if len(self.skipped_names) < 20:
            self.skipped_names.append(path)

    async def list_files(self):
        stack = [("", "root")]
        seen: set[str] = set()

        def unique(path: str) -> str:
            head, _, name = path.rpartition("/")
            stem, dot, ext = name.rpartition(".")
            if not stem:
                stem, dot, ext = name, "", ""
            n, out = 1, path
            while out in seen:
                n += 1
                out = f"{head}/{stem} ({n}){dot}{ext}" if head else f"{stem} ({n}){dot}{ext}"
            seen.add(out)
            return out

        while stack:
            prefix, folder = stack.pop()
            page = None
            while True:
                params = {"q": f"'{folder}' in parents and trashed=false", "pageSize": 1000,
                          "fields": "nextPageToken,files(id,name,mimeType,size,sha256Checksum,modifiedTime,viewedByMeTime)"}
                if page:
                    params["pageToken"] = page
                data = (await self._get(f"{API}/files", params=params)).json()
                for f in data.get("files", []):
                    name = f["name"].replace("/", "_")
                    path = prefix + (name if name.strip(". ") else "_")
                    if f["mimeType"] == FOLDER:
                        path = unique(path)
                        self._ids[path] = f["id"]
                        stack.append((path + "/", f["id"]))
                    elif "size" not in f:
                        ext = EXPORTS.get(f["mimeType"])
                        if not (self.export_native and ext):
                            self._skip_native(path)
                            continue
                        epath = unique(path + ext[0])
                        self._native[epath] = (f["id"], ext[1])
                        try:
                            blob = await self._export(epath)
                        except ProviderError:
                            self._skip_native(path)        # too large to export, or no permission
                            continue
                        yield RemoteFile(epath, len(blob), None, f.get("modifiedTime"), ext[1], f.get("viewedByMeTime"), f"{ext[1]}|{f['id']}")
                    else:
                        path = unique(path)
                        self._ids[path] = f["id"]
                        yield RemoteFile(path, int(f["size"]), f.get("sha256Checksum"), f.get("modifiedTime"), f["mimeType"], f.get("viewedByMeTime"), f["id"])
                page = data.get("nextPageToken")
                if not page:
                    break

    async def _resolve(self, path: str) -> str:
        if path in self._ids:
            return self._ids[path]
        parent_path, _, name = path.rpartition("/")
        parent = await self._resolve(parent_path) if parent_path else "root"
        data = (await self._get(f"{API}/files", params={
            "q": f"'{parent}' in parents and name='{_q(name)}' and trashed=false", "fields": "files(id)", "pageSize": 1})).json()
        if not data.get("files"):
            raise ProviderError("source file no longer exists")
        self._ids[path] = data["files"][0]["id"]
        return self._ids[path]

    async def _export(self, path: str) -> bytes:
        if self._cache and self._cache[0] == path:
            return self._cache[1]
        if path not in self._native:                  # a fresh instance (the copy run) that has not listed yet
            stem, ext = path.rsplit(".", 1) if "." in path else (path, "")
            for mime, (e, emime) in EXPORTS.items():
                if "." + ext == e:
                    parent_path, _, name = stem.rpartition("/")
                    parent = await self._resolve(parent_path) if parent_path else "root"
                    data = (await self._get(f"{API}/files", params={
                        "q": f"'{parent}' in parents and name='{_q(name)}' and mimeType='{mime}' and trashed=false",
                        "fields": "files(id)", "pageSize": 1})).json()
                    if data.get("files"):
                        self._native[path] = (data["files"][0]["id"], emime)
                        break
            if path not in self._native:
                raise ProviderError("source file no longer exists")
        fid, mime = self._native[path]
        data = check(await self._c.get(f"{API}/files/{fid}/export", params={"mimeType": mime}, headers=self._h)).content
        self._cache = (path, data)
        return data

    async def read(self, path: str, offset: int, length: int) -> bytes:
        if self.export_native and (path in self._native or any(path.endswith(e[0]) for e in EXPORTS.values())) and path not in self._ids:
            return (await self._export(path))[offset:offset + length]
        fid = await self._resolve(path)
        r = await self._c.get(f"{API}/files/{fid}", params={"alt": "media"},
                              headers={**self._h, "Range": f"bytes={offset}-{offset + length - 1}"})
        return check(r, (200, 206)).content

    async def _ensure_folder(self, folder_path: str) -> str:
        if folder_path in self._ids:
            return self._ids[folder_path]
        parent_path, _, name = folder_path.rpartition("/")
        parent = await self._ensure_folder(parent_path)
        found = (await self._get(f"{API}/files", params={
            "q": f"'{parent}' in parents and name='{_q(name)}' and mimeType='{FOLDER}' and trashed=false",
            "fields": "files(id)", "pageSize": 1})).json().get("files")
        if found:
            fid = found[0]["id"]
        else:
            r = check(await self._c.post(f"{API}/files", headers=self._h, params={"fields": "id"},
                                         json={"name": name, "mimeType": FOLDER, "parents": [parent]}))
            fid = r.json()["id"]
        self._ids[folder_path] = fid
        return fid

    async def has(self, path: str, size: int, sha256: str) -> bool:
        """Is this exact file already there? Drive allows two files with one name, so without this a repeated move doubles everything."""
        parent_path, _, name = path.rpartition("/")
        parent = await self._ensure_folder(parent_path) if parent_path else "root"
        data = (await self._get(f"{API}/files", params={
            "q": f"'{parent}' in parents and name='{_q(name)}' and trashed=false", "fields": "files(size,sha256Checksum)", "pageSize": 100})).json()
        return any(f.get("sha256Checksum") == sha256 and int(f.get("size", -1)) == size for f in data.get("files", []))

    async def start_upload(self, path: str, size: int) -> str:
        parent_path, _, name = path.rpartition("/")
        parent = await self._ensure_folder(parent_path) if parent_path else "root"
        r = check(await self._c.post(UPLOAD, params={"uploadType": "resumable", "fields": "id,size,sha256Checksum"},
                                     headers={**self._h, "X-Upload-Content-Length": str(size)},
                                     json={"name": name, "parents": [parent]}))
        url = r.headers.get("Location")
        if not url:
            raise ProviderError("Drive returned no upload session URL")
        self._sessions[url] = {"size": size, "buf": bytearray(), "sent": 0, "result": None}
        return url

    async def _send(self, url: str, s: dict, data: bytes, final: bool):
        start, total = s["sent"], s["size"]
        end = start + len(data) - 1
        rng = f"bytes {start}-{end}/{total}" if data else f"bytes */{total}"
        r = await self._c.put(url, content=data, headers={**self._h, "Content-Range": rng})
        check(r, (200, 201, 308))
        s["sent"] += len(data)
        if r.status_code in (200, 201):
            s["result"] = r.json()
        elif final:
            raise ProviderError("Drive did not accept the final piece")

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._sessions[upload_id]
        if offset != s["sent"] + len(s["buf"]):
            raise ProviderError("out-of-order upload piece")
        s["buf"] += data
        n = len(s["buf"]) // CHUNK_UNIT * CHUNK_UNIT
        # Send whole 256 KiB units now, keep the remainder (Drive rejects odd-sized non-final pieces).
        if s["sent"] + len(s["buf"]) < s["size"] and n:
            piece, s["buf"] = bytes(s["buf"][:n]), s["buf"][n:]
            await self._send(upload_id, s, piece, final=False)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._sessions.pop(upload_id)
        if s["sent"] + len(s["buf"]) != s["size"]:
            raise ProviderError("upload is missing bytes")
        await self._send(upload_id, s, bytes(s["buf"]), final=True)
        item = s["result"]
        # The hash can lag briefly after the upload; the copier falls back to its own hash if it is absent.
        meta = (await self._get(f"{API}/files/{item['id']}", params={"fields": "id,size,sha256Checksum"})).json()
        return RemoteFile(item["id"], int(meta.get("size", item.get("size", 0))), meta.get("sha256Checksum"))

    async def aclose(self):
        await self._c.aclose()
