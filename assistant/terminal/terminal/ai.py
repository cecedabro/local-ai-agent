"""Passes the AI tab's questions on to the agent's pod. Its answers are data for the page, never HTML."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

MAX_ANSWER = 2_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The agent never sends us elsewhere, so an answer that tries to is an error."""

    def redirect_request(self, *_: object) -> None:
        return None


opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


def call(base: str, method: str, path: str, body: dict | None = None, key: str = "") -> tuple[int, dict]:
    """(status, answer). Only these fixed paths; never raises for a broken or absent agent."""
    assert path in ("/chat", "/new", "/stop", "/cards", "/decide") or path.startswith("/files?path=")
    headers = {"Content-Type": "application/json", **({"X-Approve-Key": key} if key else {})}
    data = json.dumps(body or {}).encode() if method == "POST" else None
    request = urllib.request.Request(base + path, method=method, data=data, headers=headers)
    try:
        with opener.open(request, timeout=10) as response:
            got = json.loads(response.read(MAX_ANSWER))
    except urllib.error.HTTPError as e:
        return _explain(e.code, path)
    except (OSError, ValueError):
        return 502, {"detail": "the assistant does not answer"}
    if path == "/cards" and isinstance(got, list):
        got = {"cards": got}
    if not isinstance(got, dict):
        return 502, {"detail": "the assistant gave a strange answer"}
    return 200, got


def _explain(status: int, path: str) -> tuple[int, dict]:
    """The errors that the page can do something with, in our own words. Everything else is just "an error"."""
    if status == 409 and path == "/decide":
        return 409, {"detail": "this request is not waiting any more"}
    if status == 409:
        return 409, {"detail": "still working on the previous question"}
    if status == 422:
        return 422, {"detail": "that question is empty or too long"}
    if status == 404:
        return 404, {"detail": "no such file or folder, or it is closed to the assistant"}
    return 502, {"detail": "the assistant gave an error"}
