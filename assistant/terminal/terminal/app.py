"""The terminal web app: sign in with a passkey, then a WebSocket to tmux. See ../README.md for the security model.

Every request must (1) carry the login that `tailscale serve` adds, (2) be addressed to ORIGIN's host. Everything
except the sign-in page also needs a session, and everything that changes something must come from our own page.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import ai
from .config import Settings
from .pty_session import PtySession
from .store import Store

STATIC = Path(__file__).parent / "static"
LOGIN_HEADER = "tailscale-user-login"
MAX_BODY = 64 * 1024
MAX_SOCKETS = 5
log = logging.getLogger("terminal")


def challenge_of(credential: dict) -> bytes:
    """The random number that a passkey signed. We compare it with the ones we gave out."""
    data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
    return base64url_to_bytes(data["challenge"])


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    """The whole app. The functions inside share the settings and the database, so nothing is global."""
    s = settings or Settings.from_env()
    db = store or Store(s.db_path)
    cookie = "__Host-terminal" if s.secure else "terminal"
    ws_origin = s.origin.replace("http", "ws", 1)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = db
    sockets: set[WebSocket] = set()

    def login_of(conn: Request | WebSocket) -> str:
        values = conn.headers.getlist(LOGIN_HEADER)
        if len(values) == 1 and values[0]:
            return values[0]
        return "" if s.require_tailscale else "test"

    def signed_in(conn: Request | WebSocket) -> bool:
        sid = conn.cookies.get(cookie)
        return bool(sid) and db.session_ok(sid, login_of(conn), s.idle_seconds, s.max_seconds)

    def need_session(request: Request) -> None:
        if not signed_in(request):
            raise HTTPException(401, "sign in first")

    @app.middleware("http")
    async def guard(request: Request, call_next) -> Response:
        if request.url.path == "/healthz":
            return PlainTextResponse("ok")
        if not login_of(request) or request.headers.get("host") != s.host:
            response: Response = PlainTextResponse("not here", 403)
        elif request.method not in ("GET", "HEAD") and request.headers.get("origin") != s.origin:
            response = PlainTextResponse("wrong origin", 403)
        elif int(request.headers.get("content-length") or 0) > MAX_BODY or "transfer-encoding" in request.headers:
            response = PlainTextResponse("too large", 413)
        else:
            response = await call_next(request)
        response.headers.update(
            {
                # xterm.js sets styles from script, hence 'unsafe-inline' for styles only
                "Content-Security-Policy": f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                f"img-src 'self'; font-src 'self'; manifest-src 'self'; "
                f"connect-src 'self' {ws_origin}; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Opener-Policy": "same-origin",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cache-Control": "no-store",
            }
        )
        if s.secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/me")
    def me(request: Request) -> dict:
        return {"signed_in": signed_in(request)}

    # adding a passkey needs a code that only the command line can make
    @app.post("/api/register/options")
    async def register_options(request: Request) -> Response:
        body = await request.json()
        if not db.code_valid(str(body.get("code", ""))):
            raise HTTPException(403, "that code is wrong or too old")
        opts = generate_registration_options(
            rp_id=s.rp_id,
            rp_name="Homelab terminal",
            user_id=b"owner",
            user_name="owner",
            exclude_credentials=[PublicKeyCredentialDescriptor(id=p[0]) for p in db.passkeys()],
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
            ),
        )
        db.add_challenge(opts.challenge, "register")
        return Response(options_to_json(opts), media_type="application/json")

    @app.post("/api/register/verify")
    async def register_verify(request: Request) -> dict:
        body = await request.json()
        try:
            challenge = challenge_of(body["credential"])
            if not db.use_challenge(challenge, "register"):
                raise ValueError("unknown challenge")
            v = verify_registration_response(
                credential=body["credential"],
                expected_challenge=challenge,
                expected_rp_id=s.rp_id,
                expected_origin=s.origin,
                require_user_verification=True,
            )
        except Exception as exc:
            log.warning("passkey refused: %s", type(exc).__name__)
            raise HTTPException(400, "that passkey was not accepted") from exc
        if not db.use_code(str(body.get("code", ""))):
            raise HTTPException(403, "that code is wrong or too old")
        db.add_passkey(
            v.credential_id, v.credential_public_key, v.sign_count, str(body.get("name", ""))[:40] or "passkey", login_of(request)
        )
        log.warning("passkey added")
        return {"ok": True}

    @app.post("/api/login/options")
    def login_options() -> Response:
        opts = generate_authentication_options(rp_id=s.rp_id, user_verification=UserVerificationRequirement.REQUIRED)
        db.add_challenge(opts.challenge, "login")
        return Response(options_to_json(opts), media_type="application/json")

    @app.post("/api/login/verify")
    async def login_verify(request: Request) -> Response:
        body = await request.json()
        try:
            cred = body["credential"]
            challenge = challenge_of(cred)
            if not db.use_challenge(challenge, "login"):
                raise ValueError("unknown challenge")
            pid = base64url_to_bytes(cred["rawId"])
            known = db.passkey(pid)
            if not known or known[2] != login_of(request):  # the passkey belongs to one Tailscale login
                raise ValueError("unknown passkey")
            v = verify_authentication_response(
                credential=cred,
                expected_challenge=challenge,
                expected_rp_id=s.rp_id,
                expected_origin=s.origin,
                credential_public_key=known[0],
                credential_current_sign_count=known[1],
                require_user_verification=True,
            )
        except Exception as exc:
            log.warning("sign-in refused: %s", type(exc).__name__)
            raise HTTPException(401, "that passkey did not work") from exc
        db.used_passkey(pid, v.new_sign_count)
        response = JSONResponse({"ok": True})
        response.set_cookie(
            cookie,
            db.new_session(pid, known[2]),
            max_age=s.max_seconds,
            path="/",
            secure=s.secure,
            httponly=True,
            samesite="strict",
        )
        log.warning("signed in")
        return response

    @app.post("/api/logout")
    def logout(request: Request) -> Response:
        db.end_session(request.cookies.get(cookie, ""))
        response = JSONResponse({"ok": True})
        response.delete_cookie(cookie, path="/", secure=s.secure, httponly=True, samesite="strict")
        return response

    @app.get("/api/screen")
    async def screen(request: Request) -> PlainTextResponse:
        """The last lines as plain text, so a phone can select and copy them."""
        need_session(request)
        proc = await asyncio.create_subprocess_exec(*s.capture, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 10)
        return PlainTextResponse(out.decode(errors="replace"))

    # the AI tab. The agent never gets the session, and cannot reach the shell: the page is the only thing between them.
    async def ask_agent(request: Request, method: str, path: str, body: dict | None = None) -> JSONResponse:
        need_session(request)
        if not s.agent_url:
            return JSONResponse({"detail": "the assistant is not switched on yet"}, 503)
        if method == "POST":
            db.touch(request.cookies[cookie])
        status, answer = await asyncio.to_thread(ai.call, s.agent_url, method, path, body)
        return JSONResponse(answer, status)

    @app.get("/api/ai")
    async def ai_chat(request: Request) -> JSONResponse:
        need_session(request)
        if not s.hands_url:
            return await ask_agent(request, "GET", "/chat")
        # the cards come straight from the part that wrote them, so the agent cannot show a false one
        answer, (status, cards) = await asyncio.gather(
            ask_agent(request, "GET", "/chat"), asyncio.to_thread(ai.call, s.hands_url, "GET", "/cards", None, s.approve_key)
        )
        return JSONResponse({**json.loads(answer.body), "cards": cards["cards"] if status == 200 else []}, answer.status_code)

    @app.post("/api/ai/decide")
    async def ai_decide(request: Request) -> JSONResponse:
        need_session(request)
        if not s.hands_url:
            raise HTTPException(503, "changes are not switched on")
        try:
            body = await request.json()
            body = {k: str(body.get(k, "")) for k in ("id", "answer", "text")}
        except (ValueError, AttributeError) as exc:
            raise HTTPException(422, "strange answer") from exc
        db.touch(request.cookies[cookie])
        status, answer = await asyncio.to_thread(ai.call, s.hands_url, "POST", "/decide", body, s.approve_key)
        return JSONResponse(answer, status)

    @app.post("/api/ai/ask")
    async def ai_ask(request: Request) -> JSONResponse:
        need_session(request)
        try:
            body = await request.json()
            text, web = body["text"], body.get("web") is True
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(422, "ask something") from exc
        return await ask_agent(request, "POST", "/chat", {"text": str(text), "web": web})

    @app.get("/api/files")
    async def files(request: Request, path: str = "") -> JSONResponse:
        """What the assistant can read. It comes from the agent, so this tab shows its view and not everything in this pod."""
        need_session(request)
        if len(path) > 500:
            raise HTTPException(422, "that path is too long")
        db.touch(request.cookies[cookie])
        return await ask_agent(request, "GET", "/files?path=" + quote(path, safe=""))

    @app.post("/api/ai/stop")
    async def ai_stop(request: Request) -> JSONResponse:
        return await ask_agent(request, "POST", "/stop")

    @app.post("/api/ai/new")
    async def ai_new(request: Request) -> JSONResponse:
        return await ask_agent(request, "POST", "/new")

    @app.websocket("/ws")
    async def terminal(ws: WebSocket) -> None:
        # The Origin check is what stops another website, open on the same phone, from using this session.
        if ws.headers.get("origin") != s.origin or ws.headers.get("host") != s.host or not login_of(ws):
            await ws.close(4403)
            return
        await ws.accept()
        if not signed_in(ws):
            await ws.close(4401)
            return
        if len(sockets) >= MAX_SOCKETS:
            await ws.close(4429)
            return
        sockets.add(ws)
        sid = ws.cookies[cookie]
        session: PtySession | None = None
        tasks: list[asyncio.Task] = []
        code = 1000
        try:
            session = PtySession(s.command, 80, 24)

            async def output() -> int:
                while data := await session.read():
                    await ws.send_bytes(data)
                return 4000  # the shell ended

            async def keys() -> int:
                while True:
                    msg = await ws.receive()
                    if msg["type"] == "websocket.disconnect":
                        return 1000
                    if not signed_in(ws):
                        return 4401
                    if msg.get("bytes"):
                        db.touch(sid)  # only typing counts as use
                        await session.write(msg["bytes"])
                    elif msg.get("text"):
                        size = json.loads(msg["text"])
                        session.resize(int(size["cols"]), int(size["rows"]))

            async def expiry() -> int:
                while signed_in(ws):
                    await asyncio.sleep(min(15, s.idle_seconds / 4))
                return 4401

            tasks = [asyncio.create_task(t()) for t in (output, keys, expiry)]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            code = next(iter(done)).result()
        except (WebSocketDisconnect, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
            log.warning("terminal connection ended: %s", type(exc).__name__)
            code = 1011
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            sockets.discard(ws)
            if session:
                await session.close()
            with contextlib.suppress(Exception):
                await ws.close(code)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
