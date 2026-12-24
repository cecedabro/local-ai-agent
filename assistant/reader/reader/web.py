"""The internet, for the assistant: search through our own SearXNG and read public pages. Page reading comes from Dewdrop
(chat/coder/tools.py). Runs in its own pod without keys, so a page can never make it leak one. Only pages that a search
found can be opened, so a made-up address with private data in it goes nowhere."""
from __future__ import annotations

import ipaddress
import re
import socket
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from .registry import Found, ToolError, clean

MAX_BYTES = 2_000_000
UA = "Mozilla/5.0 (compatible; private-assistant/1.0)"
SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "template", "iframe"}
BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "table", "ul", "ol", "blockquote", "pre",
         "dd", "dt"}
BOT_CHECK = re.compile(r"checking your browser|just a moment\.\.\.|verify (that )?you are (a )?human|are you a robot|enable javascript", re.I)


class Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in SKIP:
            self.skip += 1
        elif tag == "title":
            self.title = True
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.title = False
        elif tag in BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip and not self.title:
            self.out.append(data)


def html_text(html: str) -> str:
    p = Text()
    p.feed(html)
    p.close()
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r" *\n *", "\n", text)).strip()


def is_public(host: str, resolve: Callable = socket.getaddrinfo) -> bool:
    """Every address of this host is on the internet, not at home. The network policy of the pod says the same."""
    try:
        found = {info[4][0] for info in resolve(host, None)}
    except (OSError, UnicodeError):
        return False
    return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)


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
    return "\n".join(paragraphs[first + (same - 1) // 2:])[:room]             # the middle one: some text before and after


class Web:
    def __init__(self, searxng: str, transport: httpx.BaseTransport | None = None, resolve: Callable = socket.getaddrinfo) -> None:
        self.searxng, self.resolve = searxng.rstrip("/"), resolve
        self.http = httpx.Client(timeout=12, transport=transport, headers={"User-Agent": UA}, follow_redirects=False)
        self.found: OrderedDict[str, str] = OrderedDict()                # address -> title, of the pages that may be opened

    def web_search(self, query: str) -> Found:
        query = clean(query, 200)
        try:
            res = self.http.get(self.searxng + "/search", params={"q": query, "format": "json"}, timeout=20)
            res.raise_for_status()
            hits = [h for h in res.json().get("results", []) if str(h.get("url", "")).startswith("https://")][:6]
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError("the search engine did not answer") from e
        if not hits:
            raise ToolError("nothing found; try other words")
        for h in hits:
            self.found[h["url"]] = str(h.get("title") or h["url"])[:160]
        while len(self.found) > 300:
            self.found.popitem(last=False)

        def read(h: dict) -> str:
            try:
                return passage(self._page(h["url"]), query, 1300)
            except ToolError:
                return str(h.get("content") or "")[:400]
        with ThreadPoolExecutor(3) as pool:
            texts = list(pool.map(read, hits[:3])) + [str(h.get("content") or "")[:300] for h in hits[3:]]
        return Found("", [{"title": self.found[h["url"]], "url": h["url"], "text": t or "(no text)"} for h, t in zip(hits, texts, strict=True)])

    def read_page(self, url: str, words: str) -> Found:
        if url not in self.found:
            raise ToolError("only a page that web_search found can be opened")
        return Found("", [{"title": self.found[url], "url": url, "text": passage(self._page(url), words, 4000)}])

    def _page(self, url: str) -> str:
        for _ in range(4):
            parts = urlsplit(url)
            try:
                port = parts.port
            except ValueError as e:
                raise ToolError("a strange address") from e
            if parts.scheme != "https" or not parts.hostname or port not in (None, 443) or not is_public(parts.hostname, self.resolve):
                raise ToolError("only public pages can be opened")
            try:
                with self.http.stream("GET", url, headers={"Accept": "text/html,text/plain;q=0.9"}) as res:
                    if res.is_redirect and res.headers.get("location"):
                        url = urljoin(url, res.headers["location"])
                        continue
                    if res.status_code != 200:
                        raise ToolError(f"the page answered {res.status_code}")
                    kind = res.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind not in ("text/html", "text/plain", "application/xhtml+xml", "text/markdown", ""):
                        raise ToolError("this is not a text page")
                    raw = b""
                    for chunk in res.iter_bytes():
                        raw += chunk
                        if len(raw) >= MAX_BYTES:
                            break
                    body = raw[:MAX_BYTES].decode(res.encoding or "utf-8", errors="replace")
            except (httpx.HTTPError, LookupError) as e:
                raise ToolError("the page did not load") from e
            text = body.strip() if kind.startswith("text/") and kind != "text/html" else html_text(body)
            if len(text) < 1500 and BOT_CHECK.search(text):
                raise ToolError("the page only lets browsers in")
            return text
        raise ToolError("too many redirects")
