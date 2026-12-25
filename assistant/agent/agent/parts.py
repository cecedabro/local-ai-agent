"""The other programs that the agent uses. Each runs in its own pod, with only the rights it needs:

- the reader looks into the cluster, the downloads, the repos and the documentation;
- the web part (the same program as the reader, started differently) searches the internet;
- the hands can change a few things, after the owner pressed a button.
"""
from __future__ import annotations

import logging

import httpx

from .model import ModelError

log = logging.getLogger("uvicorn.error")


class Reader:
    """A part with tools that only look: the reader itself, or the web part."""

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=url, timeout=httpx.Timeout(120, connect=5), transport=transport)

    def tools(self) -> list[dict]:
        """The tools of this part, as the model needs them. Raises ModelError when the part is away."""
        try:
            response = self.http.get("/tools", timeout=10)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ModelError("the part that looks into the cluster (the reader) does not answer") from e

    def browse(self, path: str) -> dict | None:
        """One folder or file, for the owner's files tab. None: there is no such thing."""
        try:
            response = self.http.get("/browse", params={"path": path}, timeout=30)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ModelError("the part that reads files does not answer") from e

    def call(self, name: str, arguments: dict) -> tuple[bool, str, list[dict]]:
        """Runs one tool: (did it work, the result as text, its sources as [{"title", "url", "text"}])."""
        try:
            response = self.http.post("/call", json={"name": name, "arguments": arguments})
            response.raise_for_status()
            got = response.json()
            sources = [{k: str(source[k]) for k in ("title", "url", "text")} for source in got.get("sources", [])
                       if str(source["url"]).startswith("https://")]
            return bool(got["ok"]), str(got["text"]), sources
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False, "this tool did not answer", []


class Hands(Reader):
    """The part that can change things. It writes the card itself. From here we can only ask, wait, and take the question back;
    approving goes through another door, which the agent cannot reach."""

    def propose(self, name: str, arguments: dict, magnet: str) -> tuple[str, str]:
        """Asks for a card: (id of the card, its text), or ("", why there is no card)."""
        try:
            response = self.http.post("/propose", json={"name": name, "arguments": arguments, "magnet": magnet})
            response.raise_for_status()
            got = response.json()
            return str(got.get("id") or "") if got["ok"] else "", str(got["text"])
        except (httpx.HTTPError, ValueError, KeyError):
            return "", "the part that makes changes does not answer"

    def card(self, card: str) -> dict:
        """How a card is doing: {"status", "note"}. No answer counts as "waiting", so we just ask again."""
        try:
            response = self.http.get(f"/cards/{card}", timeout=5)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            return {"status": "waiting", "note": ""}

    def cancel(self, card: str) -> None:
        """Takes a card back that still waits, after the owner pressed stop."""
        try:
            self.http.post(f"/cancel/{card}", timeout=5)
        except httpx.HTTPError:
            log.error("a card could not be taken back; it ends by itself in five minutes")
