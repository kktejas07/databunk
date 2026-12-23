"""SFTP connector (asyncssh). UNVERIFIED against real servers: tested against an in-process asyncssh SFTP server.

Credential string is JSON: host, port, username, password or private_key, host_key (the server's key pinned when the
connection was made; any other key is refused), base_path. Writes go to a temporary name and are renamed when complete, so a
half-copied file never looks finished. SFTP has no hash call, so the copier verifies by the hash of the bytes it sent.
"""
import json
import posixpath

import asyncssh

from ..cloudcopy import ProviderError, RemoteFile


def connect_args(cfg: dict) -> dict:
    kw = {"host": cfg["host"], "port": int(cfg.get("port") or 22), "username": cfg["username"], "connect_timeout": 20}
    if cfg.get("private_key"):
        kw["client_keys"] = [asyncssh.import_private_key(cfg["private_key"], cfg.get("passphrase") or None)]
        kw["password"] = None
    else:
        kw["password"] = cfg["password"]
        kw["client_keys"] = None
    kw["known_hosts"] = ([asyncssh.import_public_key(cfg["host_key"])], [], []) if cfg.get("host_key") else None
    return kw


class Sftp:
    name = "sftp"

    def __init__(self, token: str):
        self.cfg = json.loads(token)
        self.base = "/" + (self.cfg.get("base_path") or "").strip("/")
        self._conn = self._sftp = None
        self._up: dict[str, dict] = {}
        self._n = 0

    async def _open(self):
        if self._sftp is None:
            try:
                self._conn = await asyncssh.connect(**connect_args(self.cfg))
                self._sftp = await self._conn.start_sftp_client()
            except (OSError, asyncssh.Error) as e:
                raise ProviderError(f"Could not connect to the SFTP server ({type(e).__name__})")
        return self._sftp

    def _abs(self, path: str) -> str:
        p = posixpath.normpath(posixpath.join(self.base, path))
        if p != self.base and not p.startswith(self.base.rstrip("/") + "/"):
            raise ProviderError("path escapes the base folder")
        return p

    async def list_files(self):
        sftp = await self._open()
        stack = [""]
        while stack:
            rel = stack.pop()
            try:
                async for e in sftp.scandir(self._abs(rel) if rel else self.base):
                    if e.filename in (".", ".."):
                        continue
                    r = posixpath.join(rel, e.filename)
                    if e.attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY:
                        stack.append(r)
                    elif e.attrs.type == asyncssh.FILEXFER_TYPE_REGULAR:
                        mt = e.attrs.mtime
                        yield RemoteFile(r, int(e.attrs.size or 0), None, None if mt is None else _iso(mt))
            except asyncssh.SFTPError as ex:
                raise ProviderError(f"SFTP listing failed: {ex.reason}")

    async def read(self, path: str, offset: int, length: int) -> bytes:
        sftp = await self._open()
        try:
            async with sftp.open(self._abs(path), "rb") as f:
                return await f.read(length, offset)
        except asyncssh.SFTPError as ex:
            raise ProviderError(f"SFTP read failed: {ex.reason}")

    async def start_upload(self, path: str, size: int) -> str:
        sftp = await self._open()
        final = self._abs(path)
        tmp = final + ".databunk-part"
        try:
            await sftp.makedirs(posixpath.dirname(final), exist_ok=True)
            f = await sftp.open(tmp, "wb")
        except asyncssh.SFTPError as ex:
            raise ProviderError(f"SFTP could not create the file: {ex.reason}")
        self._n += 1
        uid = f"sftp-{self._n}"
        self._up[uid] = {"f": f, "tmp": tmp, "final": final, "size": size, "sent": 0, "rel": path}
        return uid

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._up[upload_id]
        if offset != s["sent"]:
            raise ProviderError("out-of-order upload piece")
        try:
            await s["f"].write(data, offset)
        except asyncssh.SFTPError as ex:
            raise ProviderError(f"SFTP write failed: {ex.reason}")
        s["sent"] += len(data)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._up.pop(upload_id)
        await s["f"].close()
        sftp = await self._open()
        if s["sent"] != s["size"]:
            await _quiet(sftp.remove(s["tmp"]))
            raise ProviderError("upload is missing bytes")
        try:
            await sftp.posix_rename(s["tmp"], s["final"])
        except asyncssh.SFTPError:
            try:
                await sftp.remove(s["final"])
                await sftp.rename(s["tmp"], s["final"])
            except asyncssh.SFTPError as ex:
                raise ProviderError(f"SFTP could not finish the file: {ex.reason}")
        return RemoteFile(s["rel"], s["size"], None)

    async def aclose(self):
        for s in self._up.values():
            await _quiet(s["f"].close())
        if self._conn:
            self._conn.close()
            await self._conn.wait_closed()


async def _quiet(aw):
    try:
        await aw
    except Exception:
        pass


def _iso(ts: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()
