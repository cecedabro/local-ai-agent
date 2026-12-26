#!/usr/bin/env python3
"""The door in front of llama-server: encrypted for whoever asks for it, on the same port as before.

llama-server is built without TLS, so prompts crossed the home network readable. This program listens on the old port. A
connection that starts with a TLS handshake is decrypted here and passed on; a plain one is passed on as it is (the devbox and
others still use that). With PLAIN=local only programs on this PC may still talk plain.
The homelab runs the same file next to every service Dewdrop talks to (apps/platform/tls-front in the homelab repo).
It stores and logs nothing about the traffic. Python 3.11+, standard library only. Contract: pc/tls-front/README.md.
"""
from __future__ import annotations

import os
import resource
import select
import socket
import ssl
import sys
import threading

HELLO = 10                    # seconds for the first byte and the handshake
CHUNK = 65536
MAX_OPEN = int(os.environ.get("MAX_OPEN", "64"))      # connections at the same time


def _starts_with_tls(conn: socket.socket) -> bool | None:
    """Looks at the first byte without taking it. None: the other side said nothing."""
    first = conn.recv(1, socket.MSG_PEEK)
    return first == b"\x16" if first else None


def _pump(a: socket.socket, b: socket.socket) -> None:
    """Copies both ways until both sides are done. Never reads ahead of a slow receiver."""
    a.settimeout(None)
    b.settimeout(None)
    other, reading = {a: b, b: a}, {a, b}
    while reading:
        # bytes that TLS already decrypted do not show up in select()
        ready = [s for s in reading if isinstance(s, ssl.SSLSocket) and s.pending()] or select.select(list(reading), [], [])[0]
        for s in ready:
            data = s.recv(CHUNK)
            if data:
                other[s].sendall(data)
                continue
            reading.discard(s)
            if isinstance(other[s], ssl.SSLSocket):          # TLS has no "I'm done sending, go on": this is the end
                return
            try:
                other[s].shutdown(socket.SHUT_WR)
            except OSError:
                return


class Front:
    def __init__(self, listen: tuple[str, int], target: tuple[str, int], cert: str, key: str, plain: str = "all") -> None:
        if plain not in ("all", "local"):
            raise ValueError("PLAIN must be all or local")
        self.target, self.plain = target, plain
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_3
        self.tls.load_cert_chain(cert, key)
        self.slots = threading.BoundedSemaphore(MAX_OPEN)
        self.server = socket.create_server(listen, backlog=64)
        self.port = self.server.getsockname()[1]

    def serve(self) -> None:
        while True:
            try:
                conn, peer = self.server.accept()
            except OSError:                                  # closed
                return
            if not self.slots.acquire(blocking=False):
                conn.close()
                continue
            threading.Thread(target=self._one, args=(conn, peer[0]), daemon=True).start()

    def _one(self, conn: socket.socket, peer: str) -> None:
        back = None
        try:
            conn.settimeout(HELLO)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)      # tokens go out one by one
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            tls = _starts_with_tls(conn)
            if tls is None or (not tls and self.plain == "local" and not peer.startswith("127.")):
                return
            if tls:
                conn = self.tls.wrap_socket(conn, server_side=True)
            back = socket.create_connection(self.target, timeout=HELLO)      # refused while the model is off: we hang up too
            back.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            _pump(conn, back)
        except (OSError, ValueError):                        # ssl.SSLError is an OSError
            pass
        finally:
            for s in (conn, back):
                if s is not None:
                    s.close()
            self.slots.release()

    def close(self) -> None:
        self.server.close()


def _address(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    return host, int(port)


def main() -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))     # chats pass through: a crash must not write them to a disk
    env = os.environ
    front = Front(_address(env.get("LISTEN", "0.0.0.0:8080")), _address(env.get("TARGET", "127.0.0.1:8081")),
                  env.get("CERT", "/etc/llama/tls/cert.pem"), env.get("KEY", "/etc/llama/tls/key.pem"), env.get("PLAIN", "all"))
    print(f"listening on port {front.port}, plain connections: {front.plain}", file=sys.stderr, flush=True)
    front.serve()


if __name__ == "__main__":
    main()
