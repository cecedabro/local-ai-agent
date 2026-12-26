"""The sealed channel: everything between the browser and this app that goes through /api, encrypted once more inside HTTPS (chat/ENCRYPTION.md, "On the
way"). Cloudflare ends the HTTPS, so without this it could read every chat. Human-owned (security code). The other side is static/js/tunnel.js.

  POST /api/channel {"key"}   the browser's P-256 key -> {"id", "key"}: ours, made for this channel only. Both derive two AES-256 keys, one per direction.
                              They are in memory only: a restart, or a day without use, and the browser makes a new channel by itself.
  POST /api/sealed            X-Channel: id. Body: number (8 bytes) + AES-GCM of [head length, body length, head, body, zeros]; head = {"m", "p", "h"}: method,
                              path with its query, and headers. The answer: frames of [length (4 bytes) + AES-GCM of [kind, data length, data, zeros]]; kind 0 is
                              {"status", "headers"}, 1 a piece of the body, 2 the end. No end = cut off on the way, and the browser says so.

A number is used once, so a request can't be sent again by somebody in between; it is also the nonce, with the number of the frame. Zeros fill everything up to
steps of 256 bytes: the length of a word in a streamed answer would tell a lot about it. What stays visible: that somebody talks to Dewdrop, when, about how much,
and the cookies. Someone who can change the page's own code on the way (Cloudflare could) is not stopped by this."""
from __future__ import annotations

import base64
import json
import re
import secrets
import time
from collections import OrderedDict
from typing import Any, Callable
from urllib.parse import unquote

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from .vault import _aad, _derive

OPEN, SEALED = "/api/channel", "/api/sealed"
PLAIN = (OPEN, SEALED, "/api/enter")            # /api/enter: the one-time code of a device that has no page yet
STEP = 256
MOST = 12 * 1024 * 1024                         # one request: a file of 10 MB with everything around it
PIECE = 256 * 1024
KEEP, IDLE = 4000, 24 * 3600                    # channels, and seconds without use
HEADERS = {"content-type", "x-coder", "accept"}      # what the browser's side may say; cookies and addresses come from the outer request
_PATH = re.compile(r"/api/[^\s#]*")


class Channel:
    def __init__(self, cid: str, shared: bytes) -> None:
        self.up, self.down = (AESGCM(_derive(shared, f"channel {way} {cid}")) for way in ("up", "down"))
        self.up_aad, self.down_aad = _aad("channel", "up", cid), _aad("channel", "down", cid)
        self.used = 0.0
        self._seen: set[int] = set()
        self._floor = 0

    def first_time(self, n: int) -> bool:
        """A number counts once. Requests may overtake each other a little."""
        if n < self._floor or n in self._seen:
            return False
        self._seen.add(n)
        if len(self._seen) > 2000:
            self._floor = sorted(self._seen)[1000]
            self._seen = {x for x in self._seen if x >= self._floor}
        return True

    def open(self, raw: bytes) -> tuple[int, dict[str, Any], bytes] | None:
        """(number, head, body), or None when it is not from this channel, or was here before."""
        try:
            n = int.from_bytes(raw[:8], "big")
            text = self.up.decrypt(bytes(4) + raw[:8], raw[8:], self.up_aad)
            a, b = int.from_bytes(text[:4], "big"), int.from_bytes(text[4:8], "big")
            head, body = json.loads(text[8:8 + a]), text[8 + a:8 + a + b]
            ok = len(body) == b and isinstance(head, dict) and self.first_time(n)
        except (InvalidTag, ValueError):
            return None
        return (n, head, body) if ok else None

    def frame(self, n: int, i: int, kind: int, data: bytes) -> bytes:
        text = bytes([kind]) + len(data).to_bytes(4, "big") + data
        box = self.down.encrypt(i.to_bytes(4, "big") + n.to_bytes(8, "big"), text + bytes(-len(text) % STEP), self.down_aad)
        return len(box).to_bytes(4, "big") + box


class Channels:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._all: OrderedDict[str, Channel] = OrderedDict()

    def make(self, theirs: Any) -> tuple[str, str]:
        """(id, our public key). ValueError: that is not a key."""
        try:
            point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(theirs, validate=True))
        except TypeError:
            raise ValueError("not a key") from None
        mine, cid = ec.generate_private_key(ec.SECP256R1()), secrets.token_urlsafe(16)
        ch = self._all[cid] = Channel(cid, mine.exchange(ec.ECDH(), point))
        ch.used = self._clock()
        while len(self._all) > KEEP or ch.used - next(iter(self._all.values())).used > IDLE:
            self._all.popitem(last=False)
        return cid, base64.b64encode(mine.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)).decode()

    def get(self, cid: str) -> Channel | None:
        ch = self._all.get(cid)
        if ch is None or self._clock() - ch.used > IDLE:
            return None
        ch.used = self._clock()
        self._all.move_to_end(cid)
        return ch


def install(app: FastAPI) -> None:
    app.state.channels = Channels()

    @app.middleware("http")
    async def sealed_only(request: Request, call_next):
        path = request.url.path
        if app.state.settings.SEALED_ONLY and path.startswith("/api/") and path not in PLAIN and not request.scope.get("sealed"):
            return JSONResponse({"error": "Dewdrop was updated. Load this page again."}, status_code=426)
        return await call_next(request)

    @app.post(OPEN)
    async def make(request: Request) -> Response:
        try:
            cid, key = app.state.channels.make((await request.json()).get("key"))
        except (ValueError, AttributeError):
            return JSONResponse({"error": "not a key"}, status_code=400)
        return JSONResponse({"id": cid, "key": key}, headers={"Cache-Control": "no-store"})

    @app.post(SEALED)
    async def unknown() -> Response:
        """Unseal passes on what it can't open: behind the gate, so a stranger sees the locked page. The browser makes a new channel and asks again."""
        return JSONResponse({"error": "channel"}, status_code=409)


class Unseal:
    """Outside the app: opens a sealed request, hands it on as the request it is, and seals what comes back. The gate, the login and the lock behind it
    see no difference."""

    def __init__(self, app, channels: Channels) -> None:
        self.app, self.channels = app, channels

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] != SEALED or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        outer = {k.lower(): v for k, v in scope["headers"]}
        ch = self.channels.get(outer.get(b"x-channel", b"").decode("latin-1"))
        raw = bytearray()
        more = ch is not None
        while more:
            m = await receive()
            if m["type"] != "http.request":
                return
            raw += m.get("body", b"")
            more = m.get("more_body", False)
            if len(raw) > MOST:
                return await JSONResponse({"error": "That is too big (max 10 MB)."}, status_code=413)(scope, receive, send)
        got = ch.open(bytes(raw)) if ch else None
        inner = self._scope(scope, got[1], len(got[2])) if got else None
        if inner is None:
            return await self.app(scope, receive, send)
        n, _, body = got
        given = False
        i = 0

        async def take():
            nonlocal given
            if given:
                return await receive()                                           # only "the browser left" can still come
            given = True
            return {"type": "http.request", "body": body, "more_body": False}

        def frame(kind: int, data: bytes) -> bytes:
            nonlocal i
            i += 1
            return ch.frame(n, i - 1, kind, data)

        async def give(m) -> None:
            if m["type"] == "http.response.start":
                headers = [(k.decode("latin-1").lower(), v.decode("latin-1")) for k, v in m["headers"]]
                stream = any(k == "content-type" and v.startswith("text/event-stream") for k, v in headers)
                await send({"type": "http.response.start", "status": 200, "headers": [
                    (b"content-type", b"text/event-stream" if stream else b"application/octet-stream"),       # an event stream is passed on at once
                    (b"cache-control", b"no-store, no-transform"), (b"x-content-type-options", b"nosniff"),
                    *((k, v) for k, v in m["headers"] if k.lower() == b"set-cookie")]})                    # only the browser itself can keep those
                head = json.dumps({"status": m["status"], "headers": [h for h in headers if h[0] not in ("set-cookie", "content-length")]}).encode()
                await send({"type": "http.response.body", "body": frame(0, head), "more_body": True})
            elif m["type"] == "http.response.body":
                data, last = m.get("body", b""), not m.get("more_body", False)
                out = [frame(1, data[at:at + PIECE]) for at in range(0, len(data), PIECE)] + ([frame(2, b"")] if last else [])
                if out:
                    await send({"type": "http.response.body", "body": b"".join(out), "more_body": not last})
        await self.app(inner, take, give)

    @staticmethod
    def _scope(scope, head: dict[str, Any], size: int):
        method, path, headers = head.get("m"), head.get("p"), head.get("h") or {}
        if method not in ("GET", "POST", "PATCH", "DELETE", "PUT") or not isinstance(path, str) or not _PATH.fullmatch(path) or not isinstance(headers, dict):
            return None
        path, _, query = path.partition("?")
        if not path.isascii() or not query.isascii() or unquote(path) in PLAIN:
            return None
        mine = [(k.lower().encode("latin-1"), v.encode("latin-1", "replace")) for k, v in headers.items() if isinstance(v, str) and k.lower() in HEADERS]
        kept = [(k, v) for k, v in scope["headers"] if k.lower() not in {*(h.encode() for h in HEADERS), b"content-length", b"transfer-encoding", b"x-channel"}]
        return {**scope, "method": method, "path": unquote(path), "raw_path": path.encode(), "query_string": query.encode(), "sealed": True,
                "headers": [*kept, *mine, (b"content-length", str(size).encode())]}
