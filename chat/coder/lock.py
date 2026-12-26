"""The passkey lock over HTTP (chat/ENCRYPTION.md): which sessions are unlocked, and the /api/lock routes. Human-owned.

The account key of a locked account is only in this process's memory, per signed-in session, for as long as it is used.
It is never stored, logged or sent anywhere. A restart locks everyone.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import time
from typing import Any, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

from . import images, vault

IDLE = 15 * 60                                  # seconds without use before a session is locked again
PASSIVE = ("/api/channel", "/api/sealed", "/api/model", "/api/lock", "/api/browser/frame", "/api/browser/now", "/api/images/now", "/api/images/model", "/healthz", "/static/", "/manifest.json", "/apple-touch-icon.png")   # not "use"


class Keys:
    """session (hash of its cookie) -> the key of its account."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._open: dict[str, list] = {}         # {session: [username, key, last used]}

    def put(self, session: str, username: str, key: bytes) -> None:
        self._open[session] = [username, key, self._clock()]

    def get(self, session: str, use: bool) -> dict[str, bytes]:
        self.sweep()
        entry = self._open.get(session)
        if entry is None:
            return {}
        if use:
            entry[2] = self._clock()
        return {entry[0]: entry[1]}

    def drop(self, username: str, keep: str = "") -> None:
        for s in [s for s, e in self._open.items() if e[0] == username and s != keep]:
            del self._open[s]

    def sweep(self) -> None:
        now = self._clock()
        for s in [s for s, e in self._open.items() if now - e[2] >= IDLE]:
            del self._open[s]


def session_hash(request: Request) -> str:
    sid = request.cookies.get("coder_session")
    return hashlib.sha256(sid.encode()).hexdigest() if sid else ""


def is_locked(app: FastAPI, username: str) -> bool:
    """Must this request unlock first? For the pages, which then go to /unlock."""
    return username not in vault.UNLOCKED.get() and app.state.db.lock_info(username)["on"]


def _box(value: Any) -> str:
    """A device part encrypted in the browser: base64 of nonce 12 + 32 bytes + tag 16. The server can't open it."""
    try:
        if isinstance(value, str) and len(base64.b64decode(value, validate=True)) == 60:
            return value
    except (binascii.Error, ValueError):
        pass
    raise vault.VaultError("the lock did not arrive in one piece")


def install(app: FastAPI, require_session: Callable) -> None:
    app.state.keys = Keys()
    app.state.courier = vault.Courier()

    @app.middleware("http")
    async def unlock_middleware(request: Request, call_next):
        path = request.url.path
        vault.UNLOCKED.set(app.state.keys.get(session_hash(request), use=not path.startswith(PASSIVE)))
        return await call_next(request)

    @app.exception_handler(vault.Locked)
    async def locked(request: Request, exc: vault.Locked) -> JSONResponse:
        return JSONResponse({"error": "locked"}, status_code=423)

    def info(username: str) -> dict:
        i = app.state.db.lock_info(username)
        names = {bytes(p["credential_id"]): p["name"] for p in app.state.db.list_passkeys(username)}
        return {"available": i["available"], "on": i["on"], "unlocked": username in vault.UNLOCKED.get(), "username": username,
                "server_key": app.state.courier.public,
                "locks": [{"kind": x["kind"], "box": x["box"],
                           "credential": bytes_to_base64url(bytes(x["credential_id"])) if x["credential_id"] else None,
                           "name": names.get(bytes(x["credential_id"] or b""), "")} for x in i["locks"]]}

    @app.get("/api/lock")
    async def lock_get(request: Request) -> Response:
        r = require_session(request, app.state.db)
        return r if isinstance(r, Response) else JSONResponse(info(r[0]))

    @app.post("/api/lock/{action}")
    async def lock_post(action: str, request: Request) -> Response:
        """open: unlock this session. on / off: switch the lock. add: one more passkey, or a new recovery code. Each needs the
        device part, so each needs the passkey or the recovery code at that moment."""
        r = require_session(request, app.state.db)
        if isinstance(r, Response):
            return r
        username, db, keys = r[0], app.state.db, app.state.keys
        try:
            body = await request.json()
        except Exception:
            body = None
        if action not in ("open", "on", "off", "add") or not isinstance(body, dict):
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            part = app.state.courier.open(body.get("main"), username)
            cred = None
            if action == "on" or (action == "add" and "credential" in body):
                try:
                    cred = base64url_to_bytes(str(body.get("credential")))
                except ValueError:
                    cred = b""
                if cred not in {bytes(p["credential_id"]) for p in db.list_passkeys(username)}:
                    return JSONResponse({"error": "That passkey is not one of this account. Add it to Dewdrop first."}, status_code=400)
            if action in ("on", "off") and any(v.username == username and not v.done for v in app.state.live.values()):
                return JSONResponse({"error": "An answer is still being written. Try again when it is done."}, status_code=409)
            if action in ("on", "off") and images.is_drawing(app, username):
                return JSONResponse({"error": "An image is still being made. Try again when it is done."}, status_code=409)
            if action == "on":
                key = db.lock_on(username, part, cred, _box(body.get("box")), _box(body.get("recovery")))
                keys.drop(username)
                keys.put(session_hash(request), username, key)
            elif action == "off":
                db.lock_off(username, part)
                keys.drop(username)
            else:
                key = db.lock_open(username, part)
                if action == "add":
                    db.lock_add(username, "passkey" if cred else "recovery", cred, _box(body.get("box")))
                keys.put(session_hash(request), username, key)
        except vault.VaultError:
            return JSONResponse({"error": "That did not work. Nothing was changed."}, status_code=400)
        return JSONResponse({"ok": True})
