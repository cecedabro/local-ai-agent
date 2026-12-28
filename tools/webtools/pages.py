"""Reading one public web page as plain text.

The address of a page comes from a search result or from a model, so it cannot be trusted. Every address, also after a
redirect, is checked first: it must be on the public internet. That keeps a page from leading us into the home network.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from .errors import ToolError

# The name we give to websites. An app that wants another name passes `user_agent`.
USER_AGENT = "Dewdrop/1.0 (private research assistant)"
MAX_BYTES = 2_000_000          # a page larger than this is cut
MAX_PDF_BYTES = 8_000_000      # a larger PDF is refused: half a PDF cannot be read
MAX_PICTURE_BYTES = 8_000_000
MAX_REDIRECTS = 3
PAGE_CHARS = 8_000             # "text": enough of a page for a model
FULL_CHARS = 60_000            # "full": for a caller that picks the relevant part itself

REDIRECTS = (301, 302, 303, 307, 308)
HTML_TYPES = ("text/html", "application/xhtml+xml", "")        # "" = the site did not say; almost always HTML
PLAIN_TYPES = ("text/plain", "text/markdown", "text/csv", "application/json", "application/ld+json")
FEED_TYPES = ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml")      # read like HTML

# Bot checks and consent walls that are sent instead of the page. Such a "page" is never a source.
BOT_CHECK = re.compile(
    r"checking your browser|just a moment\.\.\.|verify (that )?you are (a )?human|are you a robot|"
    r"beveiligingscontrole|recaptcha|hcaptcha|attention required|access denied|"
    r"enable javascript and cookies|ddos protection", re.I)
# The site shows a cookie question first and sends us to it. We do not answer it for the user.
CONSENT = re.compile(r"^(consent|myprivacy|privacy-?gate|cookiewall)\.|/(consent|cookie-?wall)(/|$)", re.I)
EMPTY_TEXT, EMPTY_BODY = 100, 5_000     # this little text in this much HTML: the page is built by scripts, in a browser
SHORT_PAGE = 1500              # a longer page may talk about captchas without being one

# HTML elements without readable content, and elements that start a new line.
SKIPPED = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "template", "iframe"}
BLOCKS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "table", "ul", "ol",
          "blockquote", "pre", "dd", "dt"}


class _TextOfPage(HTMLParser):
    """Collects the title and the readable text while the parser walks through the HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.title = ""
        self.in_title = False
        self.skip_depth = 0     # above 0: inside one or more SKIPPED elements

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in SKIPPED:
            self.skip_depth += 1
        elif tag == "title":
            self.in_title = True
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED and self.skip_depth:
            self.skip_depth -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in BLOCKS:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        elif not self.skip_depth:
            self.out.append(data)


def html_text(html: str) -> tuple[str, str]:
    """(title, readable text) of an HTML page: no scripts, styles, menus or footers, and tidy whitespace."""
    page = _TextOfPage()
    page.feed(html)
    page.close()
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(page.out))
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return re.sub(r"\s+", " ", page.title).strip(), text


def looks_blocked(title: str, text: str) -> bool:
    """True when this is a bot check instead of the page: the title says so, or a short text does."""
    if BOT_CHECK.search(title or ""):
        return True
    return len(text or "") < SHORT_PAGE and bool(BOT_CHECK.search(text or ""))


def is_public(host: str, resolve: Callable = socket.getaddrinfo) -> bool:
    """True when every address of `host` is on the public internet.

    Not public: home network, this machine, link-local, Tailscale (100.64.0.0/10) and reserved ranges. A name that does not
    resolve is not public either. `resolve` can be replaced in tests.
    """
    try:
        found = {info[4][0] for info in resolve(host, None)}
    except (OSError, UnicodeError):
        return False
    tailscale = ipaddress.ip_network("100.64.0.0/10")
    # "fe80::1%eth0": the part behind % is a network card, not part of the address
    addresses = [ipaddress.ip_address(address.split("%")[0]) for address in found]
    return bool(addresses) and all(a.is_global and a not in tailscale for a in addresses)


def _check_address(url: str, resolve: Callable, allowed: Callable[[str], bool] | None, https_only: bool) -> str:
    """The host of `url`, or a ToolError when this address may not be opened."""
    schemes, ports = (("https",), (None, 443)) if https_only else (("http", "https"), (None, 80, 443))
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError as e:                                     # such as a port that is not a number
        raise ToolError("this is not a valid address") from e
    if parts.scheme not in schemes or not host or port not in ports:
        raise ToolError(f"only public {'https' if https_only else 'http(s)'} pages can be opened")
    if allowed is not None and not allowed(host):
        raise ToolError(f"{host} is not one of this profile's sources")
    if not is_public(host, resolve):
        raise ToolError(f"{host} is not a public address")
    return host


async def fetch_page(client: httpx.AsyncClient, url: str, resolve: Callable = socket.getaddrinfo,
                     allowed: Callable[[str], bool] | None = None, *, https_only: bool = False,
                     user_agent: str = USER_AGENT, read_pdf: Callable[[bytes], Awaitable[str]] | None = None) -> dict:
    """Read a public page: {"title", "url", "text", "full"}. "url" is the address after redirects.

    allowed: says per host if it may be opened, for a profile with a fixed list of sites.
    https_only: refuse http, also after a redirect.
    read_pdf: makes text of a PDF, or raises ToolError. Without it PDFs are refused.
    Raises ToolError with a short reason.
    """
    headers = {"User-Agent": user_agent, "Accept": "text/html,text/plain;q=0.9,*/*;q=0.5"}
    for _ in range(MAX_REDIRECTS + 1):
        host = _check_address(url, resolve, allowed, https_only)
        try:
            # We follow redirects ourselves, so that every new address is checked before we go there.
            async with client.stream("GET", url, headers=headers, follow_redirects=False, timeout=15) as response:
                if response.status_code in REDIRECTS and response.headers.get("location"):
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code != 200:
                    raise ToolError(f"the page answered {response.status_code}")
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                pdf = content_type == "application/pdf" and read_pdf is not None
                if not pdf and content_type not in HTML_TYPES + PLAIN_TYPES + FEED_TYPES:
                    raise ToolError(f"cannot read {content_type} pages")
                raw, limit = bytearray(), MAX_PDF_BYTES if pdf else MAX_BYTES
                async for chunk in response.aiter_bytes():
                    raw += chunk
                    if len(raw) >= limit:
                        break
                if pdf and len(raw) >= limit:
                    raise ToolError("this PDF is too large to read")
                body = "" if pdf else bytes(raw[:limit]).decode(response.encoding or "utf-8", errors="replace")
        except (httpx.HTTPError, LookupError) as e:             # LookupError: a character set that does not exist
            raise ToolError(f"could not load the page ({type(e).__name__})") from e
        if pdf:
            text = (await read_pdf(bytes(raw))).strip()
            name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])[:120]
            return {"title": name or host, "url": url, "text": text[:PAGE_CHARS], "full": text[:FULL_CHARS]}
        title, text = ("", body.strip()) if content_type in PLAIN_TYPES else html_text(body)
        if CONSENT.search(host) or CONSENT.search(urlsplit(url).path):
            raise ToolError("the site first asks a question about cookies, which only the user can answer in a browser")
        if looks_blocked(title, text):
            raise ToolError("blocked by a bot check")
        if content_type in HTML_TYPES and len(text) < EMPTY_TEXT and len(body) > EMPTY_BODY:
            raise ToolError("this page shows its text only in a browser")
        return {"title": title or host, "url": url, "text": text[:PAGE_CHARS], "full": text[:FULL_CHARS]}
    raise ToolError("too many redirects")


async def fetch_picture(client: httpx.AsyncClient, url: str, resolve: Callable = socket.getaddrinfo, *, user_agent: str = USER_AGENT, timeout: float = 8) -> bytes:
    """The bytes of a public picture, not looked at yet: whoever opens them has to check that it is one. Raises ToolError."""
    for _ in range(MAX_REDIRECTS + 1):
        _check_address(url, resolve, None, False)
        try:
            async with client.stream("GET", url, headers={"User-Agent": user_agent, "Accept": "image/webp,image/jpeg,image/png"}, follow_redirects=False, timeout=timeout) as response:
                if response.status_code in REDIRECTS and response.headers.get("location"):
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code != 200 or not response.headers.get("content-type", "").lower().startswith("image/"):
                    raise ToolError(f"no picture (answer {response.status_code})")
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_PICTURE_BYTES:
                        raise ToolError("this picture is too large")
                return bytes(raw)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            raise ToolError(f"could not load the picture ({type(e).__name__})") from e
    raise ToolError("too many redirects")
