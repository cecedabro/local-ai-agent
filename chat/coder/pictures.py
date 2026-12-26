"""Pictures for Claude sessions (chat/SPEC.md §25): a small service of its own next to Dewdrop, reached at home and over Tailscale only. Human-owned.

It has its own key and knows no accounts, chats or stored pictures: whoever has the key can have a picture made, and nothing else. The models, styles and
rules are those of the Images page. The rules are asked here, on the server, so a script can't skip them. Nothing is stored and no text goes in a log.

    uvicorn --factory coder.pictures:create_app
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
from datetime import date
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from studio import engine, rules

from . import images, inside
from .config import Settings

log = logging.getLogger("dewdrop.pictures")
FIELDS = {"prompt", "model", "style", "size", "seed", "steps", "cfg", "photo"}
BODY_MOST = 10_000_000                       # a form with a photo in it


def for_scripts(presets: dict[str, Any]) -> dict[str, Any]:
    """Only the models with `scripts = true`: made in bulk, nobody has looked at a picture before it is used, and some licences ask for that."""
    models = {k: m for k, m in presets["models"].items() if m.get("scripts")}
    return {**presets, "models": models, "styles": {k: s for k, s in presets["styles"].items() if s.get("model") is None or s["model"] in models}}


def create_app(settings: dict | None = None) -> FastAPI:
    s = Settings(settings)
    inside.check(s)
    if len(s.PICTURES_KEY) < 32 or not s.ADMIN_USER:
        raise ValueError("PICTURES_KEY (32 characters or more) and ADMIN_USER are needed")
    presets = for_scripts(engine.presets())
    app = FastAPI(title="Dewdrop pictures", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.made = {"day": date.today(), "count": 0}       # for a rule like max_per_day; in memory only

    def stranger(request: Request) -> Response | None:
        key = request.headers.get("authorization", "").removeprefix("Bearer ").encode()
        return None if hmac.compare_digest(key, s.PICTURES_KEY.encode()) else JSONResponse({"error": "unknown key"}, status_code=401)

    def made_today() -> int:
        if app.state.made["day"] != date.today():
            app.state.made = {"day": date.today(), "count": 0}
        return app.state.made["count"]

    @app.get("/healthz")
    def healthz() -> Response:
        return Response("ok")

    @app.get("/v1/options")
    def options(request: Request) -> Response:
        return stranger(request) or JSONResponse(engine.options(presets))

    @app.post("/v1/pictures")
    async def make(request: Request) -> Response:
        """One picture. The answer is a line of JSON per step ({"stage", "at", "of"}) and at the end {"png": base64, "settings"} or {"error"}."""
        if no := stranger(request):
            return no
        raw = bytearray()
        async for part in request.stream():
            raw += part
            if len(raw) > BODY_MOST:
                return JSONResponse({"error": "too large"}, status_code=413)
        try:
            form = json.loads(raw)
            if not isinstance(form, dict):
                raise ValueError
        except ValueError:
            return JSONResponse({"error": "not a JSON object"}, status_code=400)
        if wrong := sorted(set(form) - FIELDS):
            return JSONResponse({"error": f"unknown: {', '.join(wrong)[:200]}"}, status_code=422)
        try:
            photo = await asyncio.to_thread(images.open_photo, form["photo"]) if form.get("photo") is not None else None
            job, remember = engine.job(presets, form, photo.size if photo else None)
        except engine.Wrong as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        # made for the owner of the key, so his own rules count too
        why = rules.check({**{k: job[k] for k in ("prompt", "width", "height", "count")}, "made_today": made_today(), "photo": photo is not None}, s.ADMIN_USER)
        if why:
            return JSONResponse({"error": why}, status_code=422)
        if photo:
            job["photo"] = await asyncio.to_thread(images.for_engine, photo, job["width"], job["height"])
        return StreamingResponse(lines(job, remember), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    async def lines(job: dict[str, Any], remember: dict[str, Any]) -> AsyncIterator[str]:
        """When the caller leaves, this stops, the connection to the gateway closes, and the gateway stops the engine."""
        def line(obj: dict[str, Any]) -> str:
            return json.dumps(obj) + "\n"

        yield line({"stage": "waiting", "at": 0, "of": 0})
        try:
            async for event in engine.draw(s.GATEWAY_URL, s.GATEWAY_KEY, job, verify=inside.verify(s)):
                if "png" in event:
                    made_today()
                    app.state.made["count"] += 1
                    yield line({"png": base64.b64encode(event["png"]).decode(), "settings": remember})
                else:
                    yield line({k: event[k] for k in ("stage", "at", "of")})
        except engine.Failed as e:
            yield line({"error": str(e)})
        except Exception as e:                               # only the kind: a message could hold the text
            log.error("a picture failed: %s", type(e).__name__)
            yield line({"error": "Something went wrong with this picture."})

    return app
