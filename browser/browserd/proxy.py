"""The browser's only way out. Every connection of Chromium comes here first, on this machine's own address.

home: the name is looked up here, every address must be public, and the connection goes to exactly the address that was checked.
vpn:  no lookup (that would tell the home provider which site is visited); the VPN's proxy gets the name.
Only ports 80 and 443. Nothing is logged. Human-owned (security code).
"""
from __future__ import annotations

import asyncio
import socket
from typing import Callable
from urllib.parse import urlsplit

from webtools.names import by_name
from webtools.pages import is_public

HEAD = 32768                   # bytes of a request's first lines
WAIT = 15                      # seconds to connect


class Refused(Exception):
    pass


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (OSError, ConnectionError):
        pass
    finally:
        writer.close()


class Door:
    def __init__(self, vpn: str = "", resolve: Callable = socket.getaddrinfo, ports: tuple[int, ...] = (80, 443)) -> None:
        """vpn: the address of the VPN's HTTP proxy; empty means out from home. resolve and ports can be replaced in tests."""
        self.vpn, self.resolve, self.ports = vpn, resolve, ports
        self.server: asyncio.Server | None = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0, limit=HEAD)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server:
            self.server.close()

    async def _out(self, host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """A connection to the site (home), or to the VPN's proxy."""
        if port not in self.ports:
            raise Refused
        if self.vpn:
            if not is_public(host, by_name):
                raise Refused
            at = urlsplit(self.vpn)
            return await asyncio.wait_for(asyncio.open_connection(at.hostname, at.port or 80), WAIT)
        loop = asyncio.get_running_loop()
        try:
            found = await asyncio.wait_for(loop.run_in_executor(None, lambda: self.resolve(host, port, type=socket.SOCK_STREAM)), WAIT)
        except (OSError, UnicodeError) as e:
            raise Refused from e
        if not is_public(host, lambda *_: found):
            raise Refused
        # IPv4 first: the cluster has no way out over IPv6. The checked address, not the name: a second lookup could differ.
        found = sorted(found, key=lambda f: f[0] != socket.AF_INET)
        return await asyncio.wait_for(asyncio.open_connection(found[0][4][0], port), WAIT)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        out = None
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), WAIT)
            first, _, rest = head.partition(b"\r\n")
            method, target, _ = first.decode("latin-1").split(" ", 2)
            if method == "CONNECT":
                at = urlsplit("//" + target)
                in_, out = await self._out(at.hostname or "", at.port or 443)
                if self.vpn:
                    out.write(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode("latin-1"))
                    answer = await asyncio.wait_for(in_.readuntil(b"\r\n\r\n"), WAIT)
                    if b" 200" not in answer.split(b"\r\n", 1)[0]:
                        raise Refused
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:                                      # plain http: one request per connection, so each one is checked
                at = urlsplit(target)
                if at.scheme != "http":
                    raise Refused
                in_, out = await self._out(at.hostname or "", at.port or 80)
                lines = [x for x in rest.split(b"\r\n") if x and not x.lower().startswith((b"proxy-", b"connection:"))]
                path = target if self.vpn else (at.path or "/") + ("?" + at.query if at.query else "")
                out.write(b"\r\n".join([f"{method} {path} HTTP/1.1".encode("latin-1"), *lines, b"Connection: close"]) + b"\r\n\r\n")
            await asyncio.gather(_pipe(reader, out), _pipe(in_, writer))
        except (Refused, OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            try:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
            except (OSError, ConnectionError):
                pass
        finally:
            for w in (out, writer):
                if w is not None:
                    w.close()
