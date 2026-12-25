"""The agent's own small API. Only the terminal web app may call it (NetworkPolicy); that app checks who is asking."""

from __future__ import annotations

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .loop import Agent
from .model import Model, ModelError
from .parts import Hands, Reader
from .store import Store


class Question(BaseModel):
    """What the owner typed. web: the button that asks for a search on the internet."""

    text: str = Field(min_length=1, max_length=8000)
    web: bool = False


def create_app(agent: Agent) -> FastAPI:
    """The addresses the terminal app uses. The page asks for /chat again and again while an answer grows."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/chat")
    def chat() -> dict:
        return {
            "messages": agent.store.messages(),
            "busy": agent.busy.locked(),
            "model": agent.busy.locked() or agent.model.ready(),
        }

    @app.post("/chat")
    def ask(question: Question) -> dict:
        if not question.text.strip():
            raise HTTPException(422, "ask something")
        if not agent.start(question.text.strip(), question.web):
            raise HTTPException(409, "still working on the previous question")
        return {"ok": True}

    @app.get("/files")
    def files(path: str = Query("", max_length=500)) -> dict:
        try:
            got = agent.files(path)
        except ModelError as e:
            raise HTTPException(502, str(e)) from e
        if got is None:
            raise HTTPException(404, "no such file or folder, or it is closed to the assistant")
        return got

    @app.post("/stop")
    def stop() -> dict:
        agent.stop.set()
        return {"ok": True}

    @app.post("/new")
    def new() -> dict:
        if agent.busy.locked():
            raise HTTPException(409, "still working on the previous question")
        agent.store.new_chat()
        return {"ok": True}

    return app


def busy_door(agent: Agent, port: int) -> ThreadingHTTPServer:
    """A port of its own that says only yes or no. The film helper in Scopeo looks here and lets the owner go first."""

    class Door(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b'{"busy": true}' if agent.busy.locked() else b'{"busy": false}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("", port), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def from_env() -> FastAPI:
    """The program as it runs in the cluster, with its settings from the environment."""
    env = os.environ.get
    agent = Agent(
        Store(Path(env("AGENT_DB", "/data/agent.db"))),
        Model(env("MODEL_URL", "http://model:8080")),
        [Reader(url) for url in (env("READER_URL", "http://reader:8080"), env("WEB_URL", "")) if url],
        Hands(env("HANDS_URL", "")) if env("HANDS_URL") else None,
    )
    if env("BUSY_PORT"):
        busy_door(agent, int(env("BUSY_PORT", "")))
    return create_app(agent)
