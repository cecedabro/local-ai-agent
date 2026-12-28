"""The browser's own search page. Human-owned (security code).

Google and most other search engines refuse a browser that a program controls, and this one doesn't hide what it is. So Dewdrop asks our own search
engine and hands the results over; this file makes a page of them. Everything in it comes from the internet: all of it is escaped, and the page can run nothing.
"""
from __future__ import annotations

from html import escape
from urllib.parse import quote_plus, urlsplit

HOST = "search.dewdrop"                 # no real site: session.py answers for it, nothing goes out
HEADERS = {"Content-Security-Policy": "default-src 'none'; img-src https:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'", "Referrer-Policy": "no-referrer",
           "Cache-Control": "no-store"}
STYLE = """:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",sans-serif;color:#17324a;
background:linear-gradient(#e4f4ff,#fff 240px) no-repeat #fff}main{max-width:760px;margin:0 auto;padding:26px 22px 60px}h1{font-size:25px;line-height:1.25;margin:0 0 20px;letter-spacing:-.01em}
.pics{display:flex;gap:8px;margin:0 0 24px;height:118px;overflow:hidden;flex-wrap:wrap}.pics a{height:118px;flex:1 0 118px;max-width:220px;border-radius:12px;overflow:hidden;background:#dcecf7}
.pics img{width:100%;height:100%;object-fit:cover;display:block}article{padding:13px 0}article a{color:#0a5fb4;font-size:19px;line-height:1.3;text-decoration:none;font-weight:600}
article a:hover{text-decoration:underline}.at{color:#4d6d85;font-size:13.5px;margin-bottom:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}p{margin:3px 0 0;color:#38546a;font-size:15px}"""


def address(query: str) -> str:
    return f"https://{HOST}/?q={quote_plus(query)}"


def _web(url: object) -> str:
    """The address when it is one of a website, else empty."""
    try:
        p = urlsplit(str(url or ""))
        return p.geturl() if p.scheme in ("http", "https") and p.hostname else ""
    except ValueError:
        return ""


def page(query: str, found: list, pictures: list) -> str:
    rows, strip = [], []
    for r in [x for x in found if isinstance(x, dict)][:20]:
        url = _web(r.get("url"))
        if url:
            p = urlsplit(url)
            rows.append(f'<article><div class="at">{escape((p.hostname or "").removeprefix("www."))}{escape(p.path.rstrip("/"))[:80]}</div><a href="{escape(url)}">{escape(str(r.get("title") or url)[:160])}</a>'
                        f'<p>{escape(str(r.get("snippet") or "")[:300])}</p></article>')
    for r in [x for x in pictures if isinstance(x, dict)][:8]:
        url, small = _web(r.get("url")), _web(r.get("small"))
        if url and small.startswith("https:"):
            strip.append(f'<a href="{escape(url)}"><img src="{escape(small)}" alt="{escape(str(r.get("title") or "")[:80])}"></a>')
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{escape(query)}</title><style>{STYLE}</style></head><body><main><h1>{escape(query)}</h1>'
            + (f'<div class="pics">{"".join(strip)}</div>' if strip else "") + ("".join(rows) or "<p>Nothing found. Try other words.</p>") + "</main></body></html>")
