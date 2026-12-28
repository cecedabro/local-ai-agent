"""The HTTP side of the browser service. Only Dewdrop talks to it, with one key; it runs in a pod of its own. browser/README.md.

Nothing about the pages is logged: no addresses, no text, no names of people. Dewdrop gives every browser a number that says nothing.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import json
import os
import re
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from playwright.async_api import Error as PageError, async_playwright

from .proxy import Door
from .session import Session, Stop

IDLE = 15 * 60
SID = re.compile(r"[0-9a-f]{32}")


def create_app(settings: dict | None = None) -> FastAPI:
    get = {**os.environ, **(settings or {})}.get
    key, vpn, most = str(get("BROWSER_KEY") or ""), str(get("VPN_PROXY_URL") or ""), int(get("MAX_BROWSERS") or 3)
    ways = {"vpn"} if vpn else {"home"}           # one pod, one way out: never both, so nothing can take the wrong one
    if len(key) < 20:
        raise RuntimeError("BROWSER_KEY is missing or too short")
    open_: dict[str, Session] = {}
    starting = asyncio.Lock()

    async def sweep() -> None:
        while True:
            await asyncio.sleep(30)
            for sid, s in list(open_.items()):
                if time.monotonic() - s.used > IDLE and not s.busy.locked():
                    open_.pop(sid, None)
                    await s.close()

    @contextlib.asynccontextmanager
    async def life(app: FastAPI):
        async with async_playwright() as app.state.pw:
            task = asyncio.create_task(sweep())
            yield
            task.cancel()
            for s in list(open_.values()):
                await s.close()

    app = FastAPI(lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def only_dewdrop(request: Request, call_next):
        given = request.headers.get("authorization", "").encode()
        if request.url.path != "/healthz" and not hmac.compare_digest(given, f"Bearer {key}".encode()):
            return JSONResponse({"error": "not allowed"}, status_code=401)
        return await call_next(request)

    @app.exception_handler(Stop)
    async def stopped(request: Request, exc: Stop) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(PageError)
    async def broken(request: Request, exc: PageError) -> JSONResponse:
        return JSONResponse({"error": "the browser did not react"}, status_code=502)

    def none() -> JSONResponse:
        return JSONResponse({"error": "no such browser"}, status_code=404)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    @app.put("/v1/{sid}")
    async def start(sid: str, request: Request) -> Any:
        body = await request.json()
        way = body.get("way")
        if not SID.fullmatch(sid) or way not in ways:
            return JSONResponse({"error": "this browser has another way out"}, status_code=400)
        async with starting:
            s = open_.get(sid)
            if s and not s.browser.is_connected():                   # crashed
                open_.pop(sid)
                await s.close()
                s = None
            if s is None:
                if len(open_) >= most:
                    old = min(open_, key=lambda k: open_[k].used)    # the one that is unused longest makes room, if it is really unused
                    if time.monotonic() - open_[old].used < 120:
                        return JSONResponse({"error": "all browsers are in use, try again in a few minutes"}, status_code=503)
                    await open_.pop(old).close()
                door = app.state.door(way) if hasattr(app.state, "door") else Door(vpn)
                await door.start()
                s = Session(way, door)
                await s.start(app.state.pw, body.get("state"), str(get("CHROMIUM_SANDBOX") or "1") != "0", get("CHROMIUM_PATH") or None)
                open_[sid] = s
        return await s.about()

    @app.get("/v1/{sid}")
    async def about(sid: str) -> Any:
        return await open_[sid].about() if sid in open_ else none()

    @app.delete("/v1/{sid}")
    async def end(sid: str) -> Any:
        s = open_.pop(sid, None)
        if s:
            await s.close()
        return {"ok": True}

    @app.get("/v1/{sid}/state")
    async def state(sid: str) -> Any:
        return await open_[sid].state() if sid in open_ else none()

    @app.get("/v1/{sid}/frame")
    async def frame(sid: str, after: int = 0, wait: float = 20, have: int = 0, light: int = 0, dots: float = 1) -> Any:
        if sid not in open_:
            return none()
        got = await open_[sid].look(after, min(max(wait, 0), 25), have, bool(light), dots)
        if got is None:
            return Response(status_code=204)
        return Response(got[1], media_type="image/webp" if got[1][:4] == b"RIFF" else "image/jpeg",
                        headers={"X-Frame": str(got[0]), "X-Page": base64.b64encode(json.dumps(got[2]).encode()).decode()})

    @app.post("/v1/{sid}/{what}")
    async def post(sid: str, what: str, request: Request) -> Any:
        if sid not in open_:
            return none()
        s, body = open_[sid], await request.json()
        if what == "act":
            return await s.act(body)
        if what == "control" and body.get("to") in ("user", "model"):
            await s.take(body["to"])
        elif what == "input" and isinstance(body.get("events"), list):
            await s.input([e for e in body["events"] if isinstance(e, dict)])
        elif what == "size":
            await s.resize(int(body.get("width") or 0), int(body.get("height") or 0))
        else:
            return JSONResponse({"error": "bad request"}, status_code=400)
        return await s.about()

    return app
