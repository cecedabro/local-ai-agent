"""Passes the AI tab's questions on to the agent's pod. Its answers are data for the page, never HTML."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

MAX_ANSWER = 2_000_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: object) -> None:
        return None


opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


def call(base: str, method: str, path: str, body: dict | None = None, key: str = "") -> tuple[int, dict]:
    """(status, answer). Only these fixed paths; never raises for a broken or absent agent."""
    assert path in ("/chat", "/new", "/stop", "/cards", "/decide") or path.startswith("/files?path=")
    request = urllib.request.Request(base + path, method=method, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                     headers={"Content-Type": "application/json", **({"X-Approve-Key": key} if key else {})})
    try:
        with opener.open(request, timeout=10) as res:
            got = json.loads(res.read(MAX_ANSWER))
            got = {"cards": got} if path == "/cards" and isinstance(got, list) else got
            return (200, got) if isinstance(got, dict) else (502, {"detail": "the assistant gave a strange answer"})
    except urllib.error.HTTPError as e:
        return (409, {"detail": "this request is not waiting any more" if path == "/decide" else "still working on the previous question"}) if e.code == 409 else \
            (422, {"detail": "that question is empty or too long"}) if e.code == 422 else (404, {"detail": "no such file or folder, or it is closed to the assistant"}) if e.code == 404 else \
            (502, {"detail": "the assistant gave an error"})
    except (OSError, ValueError):
        return 502, {"detail": "the assistant does not answer"}
