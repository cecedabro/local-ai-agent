"""The agent's own small API. Only the terminal web app may call it (NetworkPolicy); that app checks who is asking."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .loop import Agent, Hands, Model, ModelError, Reader
from .store import Store


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    web: bool = False


def create_app(agent: Agent) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/chat")
    def chat() -> dict:
        return {"messages": agent.store.messages(), "busy": agent.busy.locked(), "model": agent.busy.locked() or agent.model.ready()}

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


def from_env() -> FastAPI:
    env = os.environ.get
    return create_app(Agent(Store(Path(env("AGENT_DB", "/data/agent.db"))), Model(env("MODEL_URL", "http://model:8080")),
                            [Reader(url) for url in (env("READER_URL", "http://reader:8080"), env("WEB_URL", "")) if url],
                            Hands(env("HANDS_URL", "")) if env("HANDS_URL") else None))
