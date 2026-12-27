"""The text of a PDF from the web. Human-owned (security code).

A strange PDF can use endless time or memory. So a separate process reads it: with limits, one at a time, and without any of
Dewdrop's settings or keys. When it goes wrong, only that process stops.
"""
from __future__ import annotations

import asyncio
import sys

MAX_PAGES = 60
MAX_CHARS = 60_000
SECONDS = 20
ENOUGH = 12                 # after this many seconds it stops at the page it is on and gives what it has
MEMORY = 128 * 1024 * 1024
_one = asyncio.Semaphore(1)


async def text_of(data: bytes, pages: int = MAX_PAGES, chars: int = MAX_CHARS) -> str:
    """The text of the first `pages` pages, at most about `chars` characters, or a ToolError."""
    from webtools.errors import ToolError
    async with _one:
        p = await asyncio.create_subprocess_exec(sys.executable, "-I", __file__, str(pages), str(chars), stdin=asyncio.subprocess.PIPE,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env={})
        try:
            out, _ = await asyncio.wait_for(p.communicate(data), SECONDS)
        except asyncio.TimeoutError:
            raise ToolError("this PDF takes too long to read") from None
        finally:
            if p.returncode is None:                 # too slow, or the user pressed stop
                p.kill()
                await p.wait()
    text = out.decode("utf-8", errors="replace").strip()
    if p.returncode != 0:
        raise ToolError("this PDF could not be read")
    if not text:
        raise ToolError("this PDF has no text (a scan)")
    return text


def _main() -> None:
    import io
    import resource
    import time
    pages, chars, started = int(sys.argv[1]), int(sys.argv[2]), time.monotonic()
    for what, limit in ((resource.RLIMIT_CPU, SECONDS), (resource.RLIMIT_DATA, MEMORY), (resource.RLIMIT_CORE, 0)):
        try:
            resource.setrlimit(what, (limit, limit))
        except (ValueError, OSError):                # macOS does not know them all
            pass
    import pypdf
    reader, size = pypdf.PdfReader(io.BytesIO(sys.stdin.buffer.read())), 0
    for i in range(min(len(reader.pages), pages)):
        text = (reader.pages[i].extract_text() or "").strip()[:chars - size]
        sys.stdout.buffer.write(text.encode("utf-8", errors="replace") + b"\n\n")
        size += len(text)
        if size >= chars or time.monotonic() - started > ENOUGH:
            break


if __name__ == "__main__":
    _main()
