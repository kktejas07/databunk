"""Stops a person pointing this server at its own network (SSRF). Used for SFTP/WebDAV addresses people type in.

Refuses loopback, private, link-local (cloud metadata 169.254.x), multicast and reserved ranges unless ALLOW_PRIVATE_HOSTS is set
(for a self-hosted install that really does reach servers on its own LAN). Every address a name resolves to must pass.
"""
import asyncio
import ipaddress
import socket

from fastapi import HTTPException

from .config import settings


def _bad(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%")[0])
    return any((a.is_private, a.is_loopback, a.is_link_local, a.is_multicast, a.is_reserved, a.is_unspecified))


async def check_host(host: str, port: int) -> None:
    if not host or len(host) > 253 or any(c in host for c in " /\\@#?"):
        raise HTTPException(400, "That server address is not valid")
    if settings.allow_private_hosts:
        return
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise HTTPException(400, "That server address could not be found")
    if not infos or any(_bad(i[4][0]) for i in infos):
        raise HTTPException(400, "Addresses on a private or internal network are not allowed here")
