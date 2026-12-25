"""The internet, for the assistant: search through our own SearXNG and read public pages.

Searching and reading come from tools/webtools, which Dewdrop uses too. This file adds what only the assistant needs: a page can
be opened only when a search found it, so a made-up address with private data in it goes nowhere. It runs in its own pod without
keys, so a page can never make it leak one.
"""

from __future__ import annotations

import asyncio
import re
import socket
from collections import OrderedDict
from collections.abc import Callable

import httpx

from webtools import pages, search
from webtools.errors import ToolError as WebToolError

from .registry import Found, ToolError, clean

USER_AGENT = "Mozilla/5.0 (compatible; private-assistant/1.0)"
NEEDS_BROWSER = re.compile(r"enable javascript", re.I)  # a short page with this has no text for us
RESULTS = 6  # search results that the model gets
READ = 3  # ... of which this many pages are opened
REMEMBERED = 300  # pages of earlier searches that may still be opened


def passage(text: str, words: str, room: int) -> str:
    """The part of a long text that is most about these words."""
    if len(text) <= room:
        return text
    want = {w for w in re.findall(r"\w{3,}", words.lower())}
    paragraphs = [p for p in re.split(r"\n+", text) if p.strip()]
    score = [sum(w in p.lower() for w in want) for p in paragraphs]
    totals = []
    for i in range(len(paragraphs)):
        total, length, j = 0, 0, i
        while j < len(paragraphs) and (j == i or length + len(paragraphs[j]) <= room):
            total += score[j]
            length += len(paragraphs[j]) + 1
            j += 1
        totals.append(total)
    first = totals.index(max(totals))
    same = next((n for n, t in enumerate(totals[first:]) if t < totals[first]), 1)
    return "\n".join(paragraphs[first + (same - 1) // 2 :])[:room]  # the middle one: some text before and after


class Web:
    """The two tools of the web part."""

    def __init__(
        self, searxng: str, transport: httpx.AsyncBaseTransport | None = None, resolve: Callable = socket.getaddrinfo
    ) -> None:
        self.searxng, self.transport, self.resolve = searxng, transport, resolve
        self.found: OrderedDict[str, str] = OrderedDict()  # address -> title, of the pages that may be opened

    # The shared tools are async and the reader's tools are not: FastAPI runs each call in a thread of its own, without an event
    # loop, so asyncio.run is safe here.
    def web_search(self, query: str) -> Found:
        """The best results. The first few pages are opened, and the model gets the part that fits the question."""
        return asyncio.run(self._search(clean(query, 200)))

    def read_page(self, url: str, words: str) -> Found:
        """More of a page that was found, chosen by what to look for."""
        if url not in self.found:
            raise ToolError("only a page that web_search found can be opened")
        return asyncio.run(self._read(url, words))

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport)

    async def _search(self, query: str) -> Found:
        async with self._client() as client:
            try:
                hits = await search.web_search(client, self.searxng, query, n=RESULTS, https_only=True, user_agent=USER_AGENT)
            except WebToolError as e:
                raise ToolError("the search engine did not answer") from e
            if not hits:
                raise ToolError("nothing found; try other words")
            self._remember(hits)
            texts = await asyncio.gather(*(self._text_or_snippet(client, hit, query) for hit in hits[:READ]))
        texts += [hit["snippet"] for hit in hits[READ:]]
        return Found(
            "",
            [
                {"title": self.found[hit["url"]], "url": hit["url"], "text": text or "(no text)"}
                for hit, text in zip(hits, texts, strict=True)
            ],
        )

    async def _read(self, url: str, words: str) -> Found:
        async with self._client() as client:
            text = await self._page(client, url)
        return Found("", [{"title": self.found[url], "url": url, "text": passage(text, words, 4000)}])

    def _remember(self, hits: list[dict]) -> None:
        """Only addresses that are remembered here can be opened by read_page."""
        for hit in hits:
            self.found[hit["url"]] = hit["title"][:160]
        while len(self.found) > REMEMBERED:
            self.found.popitem(last=False)  # the oldest

    async def _text_or_snippet(self, client: httpx.AsyncClient, hit: dict, query: str) -> str:
        """The part of the page that is about the question, or the search engine's own summary when the page does not open."""
        try:
            return passage(await self._page(client, hit["url"]), query, 1300)
        except ToolError:
            return hit["snippet"]

    async def _page(self, client: httpx.AsyncClient, url: str) -> str:
        """The text of a page, or a ToolError."""
        try:
            page = await pages.fetch_page(client, url, self.resolve, https_only=True, user_agent=USER_AGENT)
        except WebToolError as e:
            raise ToolError(str(e)) from e
        if len(page["full"]) < pages.SHORT_PAGE and NEEDS_BROWSER.search(page["full"]):
            raise ToolError("the page only lets browsers in")
        return page["full"]
