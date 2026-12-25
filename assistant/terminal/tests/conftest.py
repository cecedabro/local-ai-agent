import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
from fake_agent import KEY, Fake  # noqa: E402
from soft_authenticator import SoftAuthenticator  # noqa: E402

from terminal.app import create_app  # noqa: E402
from terminal.config import Settings  # noqa: E402
from terminal.store import Store  # noqa: E402

ME = {"Tailscale-User-Login": "owner@example.com"}


class Clock:
    offset = 0.0

    def __call__(self) -> float:
        return time.time() + self.offset


class Site:
    """The real app on a real port, so the WebSocket and the shell are real too."""

    def __init__(self, tmp: Path) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.origin = f"http://localhost:{self.port}"
        self.clock = Clock()
        self.store = Store(tmp / "t" / "terminal.db", self.clock)
        self.agent = Fake()
        self.settings = Settings(
            origin=self.origin,
            agent_url=self.agent.url,
            hands_url=self.agent.url,
            approve_key=KEY,
            db_path=tmp / "t" / "terminal.db",
            command=["/bin/sh"],
            capture=["printf", "last lines"],
        )
        self.server = uvicorn.Server(
            uvicorn.Config(create_app(self.settings, self.store), host="127.0.0.1", port=self.port, log_level="warning")
        )
        threading.Thread(target=self.server.run, daemon=True).start()
        while not self.server.started:
            time.sleep(0.02)
        self.key = SoftAuthenticator(self.origin)

    def client(self, **headers) -> httpx.Client:
        return httpx.Client(base_url=self.origin, headers={**ME, "Origin": self.origin, **headers})

    def register(self, c: httpx.Client, code: str | None = None) -> httpx.Response:
        code = code or self.store.new_code()
        r = c.post("/api/register/options", json={"code": code})
        if r.status_code != 200:
            return r
        return c.post("/api/register/verify", json={"code": code, "name": "test", "credential": self.key.create(r.text)})

    def login(self, c: httpx.Client, **kw) -> httpx.Response:
        opts = c.post("/api/login/options").text
        return c.post("/api/login/verify", json={"credential": self.key.get(opts, **kw)})

    def signed_in(self) -> httpx.Client:
        c = self.client()
        assert self.register(c).status_code == 200
        assert self.login(c).status_code == 200
        return c


@pytest.fixture
def site(tmp_path):
    os.environ["PS1"] = "$ "
    s = Site(tmp_path)
    yield s
    s.server.should_exit = True


@pytest.fixture
def parse():
    return json.loads
