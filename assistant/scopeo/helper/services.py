"""The three programs that a question needs: Scopeo itself, the part that knows the downloads, and the owner's own assistant."""

from __future__ import annotations

import logging

import httpx

from reader.registry import ToolError

log = logging.getLogger("uvicorn.error")


class Scopeo:
    """What Scopeo itself knows. It finds the person by the conversation id; this service never learns who that is."""

    def __init__(self, url: str, key: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {key}"}, timeout=20, transport=transport)

    def look(self, what: str, conversation: str, **arguments: object) -> dict:
        """what: "requests", "films", "mine" or "add". Raises "no_answer" when Scopeo does not answer."""
        try:
            res = self.http.post(f"/internal/assistant/{what}", json={"conversation": conversation, **arguments})
            res.raise_for_status()
            got = res.json()
            if not isinstance(got, dict):
                raise ValueError
            return got
        except (httpx.HTTPError, ValueError) as e:
            log.warning("scopeo %s: %s", what, type(e).__name__)
            raise ToolError("no_answer") from e


class Downloads:
    """The part of this program that has the keys of the downloads (copies.py). It runs in another pod."""

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=url, timeout=100, transport=transport)

    def get(self, what: str, film: dict) -> dict:
        """what: "status" or "copies". Its own error codes, such as "not_here", are passed on."""
        try:
            res = self.http.get(f"/{what}/{film['media_type']}/{film['tmdb_id']}")
            if res.status_code == 409:
                raise ToolError(str(res.json()["code"]))
            res.raise_for_status()
            return res.json()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            raise ToolError("no_answer") from e


class Line:
    """The owner's own assistant goes first. It uses the same graphics card, which does one thing at a time."""

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(timeout=3, transport=transport)
        self.url = url

    def free(self) -> bool:
        """True when the owner's assistant is not working on a question."""
        if not self.url:
            return True
        try:
            return not self.http.get(self.url).json()["busy"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return True  # the owner's assistant is off, so it does not use the card
