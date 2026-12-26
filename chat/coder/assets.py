"""Scripts and styles under an address of their own per release: /v-<hash>/static/js/app.js. Human-owned.

Cloudflare tells browsers to keep scripts for 4 hours, whatever the app says. After a release a browser could then run a new script with an old
module, and the page broke without a message. A new address can't be in any cache. The version is in the path, not behind a "?", so what a script
imports with "./other.js" comes from the same release."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi.templating import Jinja2Templates

HERE = Path(__file__).parent
STATIC = HERE.parent / "static"
_PATH = re.compile(r"(/v-[0-9a-f]{12})(/static/.*)", re.S)


def _version() -> str:
    h = hashlib.sha256()
    for p in sorted(STATIC.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(STATIC)).encode() + b"\0" + p.read_bytes() + b"\0")
    return "/v-" + h.hexdigest()[:12]


V = _version()


def templates() -> Jinja2Templates:
    """The pages; {{ v }} goes before /static/."""
    t = Jinja2Templates(directory=str(HERE / "templates"))
    t.env.globals["v"] = V
    return t


class Versioned:
    """The outermost layer: takes the version off, so everything behind it (the gate, the lock) just sees /static/…"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        m = _PATH.fullmatch(scope["path"]) if scope["type"] == "http" else None
        if not m:
            return await self.app(scope, receive, send)
        # another version: a page of before or after this release, while the pods change places. Right for now, so nobody may keep it.
        cache = b"public, max-age=31536000, immutable" if m[1] == V else b"no-store"

        async def out(message) -> None:
            if message["type"] == "http.response.start":
                kept = cache if message["status"] in (200, 206, 304) else b"no-store"
                message = {**message, "headers": [(k, x) for k, x in message["headers"] if k.lower() != b"cache-control"] + [(b"cache-control", kept)]}
            await send(message)
        await self.app({**scope, "path": m[2], "raw_path": m[2].encode()}, receive, out)
