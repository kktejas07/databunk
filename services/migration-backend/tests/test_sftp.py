import json

import asyncssh
import pytest
import pytest_asyncio

from app.cloudcopy import ProviderError
from app.connectors.sftp import Sftp


class Auth(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "bob" and password == "pw"


@pytest_asyncio.fixture
async def server(tmp_path):
    root = tmp_path / "root"
    (root / "docs" / "deep").mkdir(parents=True)
    (root / "docs" / "a.txt").write_bytes(b"hello sftp")
    (root / "docs" / "deep" / "b.bin").write_bytes(bytes(range(256)) * 10)
    key = asyncssh.generate_private_key("ssh-ed25519")
    acc = await asyncssh.listen("127.0.0.1", 0, server_factory=Auth, server_host_keys=[key],
                                sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=str(root).encode()))
    port = acc.sockets[0].getsockname()[1]
    pub = key.export_public_key().decode()
    yield {"port": port, "pub": pub, "root": root}
    acc.close()
    await acc.wait_closed()


def tok(srv, **over):
    return json.dumps({"host": "127.0.0.1", "port": srv["port"], "username": "bob", "password": "pw",
                       "host_key": srv["pub"], "base_path": "docs", **over})


async def test_list_read_and_upload(server):
    s = Sftp(tok(server))
    try:
        files = {f.path: f.size for f in [f async for f in s.list_files()]}
        assert files == {"a.txt": 10, "deep/b.bin": 2560}
        assert await s.read("a.txt", 6, 4) == b"sftp"
        up = await s.start_upload("new/dir/x.bin", 6)
        await s.put(up, 0, b"abc")
        assert not (server["root"] / "docs/new/dir/x.bin").exists()          # not visible until finished
        await s.put(up, 3, b"def")
        await s.finish_upload(up)
        assert (server["root"] / "docs/new/dir/x.bin").read_bytes() == b"abcdef"
        assert not list((server["root"] / "docs/new/dir").glob("*.databunk-part"))
    finally:
        await s.aclose()


async def test_short_upload_leaves_nothing_behind(server):
    s = Sftp(tok(server))
    try:
        up = await s.start_upload("short.bin", 10)
        await s.put(up, 0, b"abc")
        with pytest.raises(ProviderError, match="missing"):
            await s.finish_upload(up)
        assert not list((server["root"] / "docs").glob("short*"))
    finally:
        await s.aclose()


async def test_wrong_host_key_and_wrong_password_are_refused(server):
    other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
    for bad in (tok(server, host_key=other), tok(server, password="nope")):
        s = Sftp(bad)
        with pytest.raises(ProviderError, match="Could not connect"):
            [f async for f in s.list_files()]
        await s.aclose()


async def test_paths_cannot_escape_the_base_folder(server):
    s = Sftp(tok(server))
    try:
        with pytest.raises(ProviderError, match="escapes"):
            await s.read("../../etc/passwd", 0, 10)
    finally:
        await s.aclose()
