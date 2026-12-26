"""One image, two roles. ROLE=talk: POST /ask for Scopeo. ROLE=copies: 8080 to look (for talk), 8081 to switch (for Scopeo, with a key)."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
from collections.abc import AsyncIterator, Callable
from queue import Empty
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Path
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent.model import Model
from agent.parts import Reader
from reader.media import Arr, Qbit
from reader.registry import ToolError

from .copies import Copies
from .services import Downloads, Line, Scopeo
from .talk import Talk
from .words import ERROR, WORDS

Kind = Literal["movie", "tv"]


class Message(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=1500)


class Page(BaseModel):
    """A film as Scopeo names it: the one whose page is open, or one under the last answer."""

    media_type: Kind
    tmdb_id: int = Field(gt=0)
    title: str = Field(max_length=200)
    year: int | None = None
    state: str = Field("", max_length=20)


class Ask(BaseModel):
    """One question, with the last few messages before it. conversation is a random id; who it belongs to, only Scopeo knows."""

    conversation: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    language: Literal["nl", "en"] = "nl"
    messages: list[Message] = Field(min_length=1, max_length=6)
    page: Page | None = None
    named: list[Page] = Field([], max_length=6)  # the films under the last answer


class Switch(BaseModel):
    """The button that a person pressed: go on with this copy."""

    copy_id: str = Field(max_length=64)
    media_type: Kind
    tmdb_id: int = Field(gt=0)


def new_app() -> FastAPI:
    """An empty service that only says it is alive."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    return app


def with_key(key: str) -> Callable[..., None]:
    """A lock for an address. A key that is missing or too short lets nobody in."""
    def look(authorization: str = Header("")) -> None:
        if len(key) < 32 or not hmac.compare_digest(authorization.encode(), f"Bearer {key}".encode()):
            raise HTTPException(403, "no")

    return look


def talk_app(talk: Talk, key: str) -> FastAPI:
    """The part that talks: POST /ask answers with one JSON object on each line."""
    app = new_app()

    @app.post("/ask", dependencies=[Depends(with_key(key))])
    def ask(q: Ask) -> StreamingResponse:
        if q.messages[-1].role != "user":
            raise HTTPException(422, "the last message must be a question")

        events, stop = talk.start(
            q.conversation,
            q.language,
            [{"role": m.role, "content": m.text} for m in q.messages],
            q.page and q.page.model_dump(),
            [film.model_dump() for film in q.named],
        )

        async def lines() -> AsyncIterator[str]:
            quiet = time.monotonic()
            try:
                while True:
                    try:
                        event = events.get_nowait()
                    except Empty:
                        await asyncio.sleep(0.05)
                        if time.monotonic() - quiet < 10:
                            continue
                        event = {
                            "type": "status",
                            "code": "working",
                            "text": WORDS["working"][q.language],
                        }  # keeps the connection open
                    if event is None:
                        return
                    quiet = time.monotonic()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
            finally:
                stop.set()  # also when the person closed the page

        return StreamingResponse(
            lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        )

    return app


def guarded(run: Callable[[], dict]) -> dict | JSONResponse:
    """An error becomes a short code with a sentence in both languages."""
    try:
        return run()
    except ToolError as e:
        code = str(e) if str(e) in ERROR else "no_answer"
        return JSONResponse({"code": code, "text": ERROR[code]}, 409)


def look_app(copies: Copies) -> FastAPI:
    """The part with the downloads, for looking only."""
    app = new_app()

    @app.get("/status/{kind}/{tmdb}", response_model=None)
    def status(kind: Kind, tmdb: int = Path(gt=0)) -> dict | JSONResponse:
        return guarded(lambda: copies.status(kind, tmdb))

    @app.get("/copies/{kind}/{tmdb}", response_model=None)
    def others(kind: Kind, tmdb: int = Path(gt=0)) -> dict | JSONResponse:
        return guarded(lambda: copies.copies(kind, tmdb))

    return app


def switch_app(copies: Copies, key: str) -> FastAPI:
    """The same part, for the one thing it can change."""
    app = new_app()

    @app.post("/switch", dependencies=[Depends(with_key(key))], response_model=None)
    def switch(s: Switch) -> dict | JSONResponse:
        return guarded(lambda: copies.switch(s.copy_id, s.media_type, s.tmdb_id))

    return app


async def serve(*apps: tuple[FastAPI, int]) -> None:
    await asyncio.gather(*(uvicorn.Server(uvicorn.Config(a, host="0.0.0.0", port=p, access_log=False)).serve() for a, p in apps))


def main() -> None:
    """ROLE=copies starts the part that has the keys of the downloads; otherwise the part that talks."""
    env = os.environ.get
    if env("ROLE") == "copies":
        copies = Copies(
            Arr("Radarr", env("RADARR_URL", "http://radarr.media:7878"), env("RADARR_API_KEY", "")),
            Arr("Sonarr", env("SONARR_URL", "http://sonarr.media:8989"), env("SONARR_API_KEY", "")),
            Qbit(
                env("QBITTORRENT_URL", "http://qbittorrent.media:8080"),
                env("QBITTORRENT_USER", ""),
                env("QBITTORRENT_PASSWORD", ""),
            ),
        )
        asyncio.run(serve((look_app(copies), 8080), (switch_app(copies, env("SWITCH_KEY", "")), 8081)))
    else:
        talk = Talk(
            Model(env("MODEL_URL", "http://model:8080")),
            Scopeo(env("SCOPEO_URL", "http://scopeo.scopeo:8000"), env("SCOPEO_KEY", "")),
            Downloads(env("COPIES_URL", "http://scopeo-copies:8080")),
            Line(env("OWNER_BUSY_URL", "")),
            web=Reader(env("WEB_URL", "")) if env("WEB_URL") else None,
        )
        asyncio.run(serve((talk_app(talk, env("ASK_KEY", "")), 8080)))


if __name__ == "__main__":
    main()
