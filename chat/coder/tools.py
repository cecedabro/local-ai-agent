"""Dewdrop's side of the model's tools (chat/SPEC.md §12.3): which tools a profile offers, running a call, and what the page shows.

The looking itself (searching, reading a page, PubMed) is in tools/webtools, which the homelab assistant uses too. The names that
the rest of Dewdrop needs are imported here, so `tools.web_search` and the like keep working.
"""
from __future__ import annotations

import json
import socket
from typing import Callable
from urllib.parse import quote_plus, urlsplit

import httpx

from webtools.errors import ToolError
from webtools.pages import BOT_CHECK, FULL_CHARS, PAGE_CHARS, fetch_page, html_text, is_public, looks_blocked  # noqa: F401
from webtools.pubmed import (LANGS, PUB_TYPES, STUDY_TYPES, mesh_check, ncbi_get, pmc_id, pmc_text,  # noqa: F401
                             pubmed_id, pubmed_page, pubmed_search, pubmed_term, study_type)
from webtools.search import web_search, within

from . import pdfread

QUOTE_CHARS = 600              # the quote a source card shows (SPEC §12.4)


# ------------------------------------------------------------------ the tools offered to the model
def tool_specs(cfg: dict) -> list[dict]:
    """The tools that a profile's settings (profiles.config) allow, as OpenAI-style definitions for the model."""
    result: list[dict] = []
    sites = [s["domain"] for s in cfg.get("sources", []) if s.get("enabled") and s["kind"] == "website"]
    pubmed = any(s.get("enabled") and s["kind"] == "pubmed" for s in cfg.get("sources", []))
    if cfg.get("web"):
        result.append(_spec("web_search",
                            "Search the web. Use it for recent or factual questions you are unsure about.",
                            {"query": {"type": "string", "description": "what to search for"}}, ["query"]))
    if sites:
        result.append(_spec("search_site",
                            "Search one of the trusted websites of this profile.",
                            {"site": {"type": "string", "enum": sites}, "query": {"type": "string"}},
                            ["site", "query"]))
    if pubmed:
        result.append(_spec("search_pubmed",
                            "Search PubMed for medical studies (the profile's filters are added for you). "
                            "Use English medical terms.",
                            {"query": {"type": "string"}}, ["query"]))
    if cfg.get("web") or sites:
        result.append(_spec("open_page",
                            "Open a web page from the search results and read its text.",
                            {"url": {"type": "string"}}, ["url"]))
    return result


def _spec(name: str, desc: str, props: dict, required: list[str]) -> dict:
    """One tool in the form that the model's API expects."""
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


def describe(name: str, arguments: str) -> tuple[str, str]:
    """(phase, label) that the page shows while a tool runs, such as ("searching", 'Searching PubMed for "asthma"…')."""
    try:
        args = json.loads(arguments)
        if not isinstance(args, dict):
            args = {}
    except (json.JSONDecodeError, TypeError):
        args = {}
    q = str(args.get("query") or "").strip()[:80]
    if name == "search_pubmed":
        return ("searching", f'Searching PubMed for "{q}"…')
    elif name == "search_site":
        return ("searching", f'Searching {args.get("site") or "the site"} for "{q}"…')
    elif name == "web_search":
        return ("searching", f'Searching the web for "{q}"…')
    elif name == "open_page":
        url = str(args.get("url") or "")
        try:
            hostname = urlsplit(url).hostname or "a page"
        except Exception:
            hostname = "a page"
        return ("reading", f"Reading {hostname}…")
    return ("searching", "Looking things up…")


async def run_tool(name: str, arguments: str, cfg: dict, client: httpx.AsyncClient, searxng_url: str,
                   resolve: Callable = socket.getaddrinfo) -> tuple[str, list[dict]]:
    """Run one tool call of the model. Returns the text for the model and the new sources for the page:
    [{"title", "url", "kind", "quote", "meta" (only PubMed)}].

    Never raises for a bad call or a tool that fails: the model gets a line that starts with "Error:". The profile is checked
    again here, because a model can ask for a tool that it was not offered.
    """
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            return ("Error: the arguments were not valid JSON.", [])
    except (json.JSONDecodeError, TypeError):
        return ("Error: the arguments were not valid JSON.", [])
    sites = [s["domain"] for s in cfg.get("sources", []) if s.get("enabled") and s["kind"] == "website"]
    pub = None
    for s in cfg.get("sources", []):
        if s.get("enabled") and s["kind"] == "pubmed":
            pub = s
            break
    q = str(args.get("query") or "").strip()[:300]
    try:
        if name == "web_search":
            if not cfg.get("web") or not q:
                return (f"Error: the tool {name} is not available here.", [])
            res = await web_search(client, searxng_url, q)
            return (_results(res), [{"title": r["title"], "url": r["url"], "kind": "web", "quote": r["snippet"]} for r in res])
        if name == "search_site":
            if not sites or not q or args.get("site") not in sites:
                return (f"Error: the tool {name} is not available here.", [])
            res = await web_search(client, searxng_url, q, site=args["site"])
            return (_results(res), [{"title": r["title"], "url": r["url"], "kind": "site", "quote": r["snippet"]} for r in res])
        if name == "search_pubmed":
            if not pub or not q:
                return (f"Error: the tool {name} is not available here.", [])
            res = await pubmed_search(client, q, pub.get("filters"))
            if not res:
                return ("No studies found with these filters. Try other English terms.", [])
            out = [{"title": a["title"], "journal": a["journal"], "year": a["year"],
                    "types": a["types"], "abstract": a["abstract"], "url": a["url"]} for a in res]
            meta = []
            for a in res:
                parts = [p for p in (a["journal"], a["year"]) if p]
                meta.append(" · ".join(parts))
            return (json.dumps(out, ensure_ascii=False),
                    [{"title": a["title"], "url": a["url"], "kind": "pubmed", "meta": m, "quote": _cut(a["abstract"])}
                     for a, m in zip(res, meta)])
        if name == "open_page":
            if not cfg.get("web") and not sites:
                return (f"Error: the tool {name} is not available here.", [])
            allowed = None if cfg.get("web") else (lambda h: any(within(h, d) for d in sites))
            url = str(args.get("url") or "")
            host = urlsplit(url).hostname or ""
            if allowed is not None and not allowed(host):
                raise ToolError(f"{host} is not one of this profile's sources")
            if pmc_id(url):                          # these two sites refuse programs, but have a service for them
                page = await pmc_text(client, pmc_id(url))
            elif pubmed_id(url):
                page = await pubmed_page(client, pubmed_id(url))
            else:
                page = await fetch_page(client, url, resolve, allowed, read_pdf=pdfread.text_of)
            return (f"{page['title']}\n{page['url']}\n\n{page['text']}",
                    [{"title": page["title"], "url": page["url"], "kind": "page", "quote": _cut(page["text"])}])
    except ToolError as e:
        if name == "open_page":
            return (f"Error: {e}. Use the search results' own texts or open another result.", [])
        return (f"Error: {e}", [])
    except ValueError:                               # an address that is no address at all
        return ("Error: this is not a valid address.", [])
    return (f"Error: the tool {name} is not available here.", [])


def trail_step(name: str, arguments: str, found: list[dict]) -> dict:
    """One step of the search trail that the page shows under an answer (SPEC §13.3)."""
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            args = {}
    except (json.JSONDecodeError, TypeError):
        args = {}
    q = str(args.get("query") or "").strip()

    if name == "open_page":
        url = str(args.get("url") or "")
        if found:
            title = found[0].get("title") or url
            url_out = found[0].get("url") or url
        else:
            title = url
            url_out = url
        return {"kind": "read", "title": title, "url": url_out}

    if name == "search_pubmed":
        return {
            "kind": "search",
            "source": "PubMed",
            "query": q,
            "found": len(found),
            "url": "https://pubmed.ncbi.nlm.nih.gov/?term=" + quote_plus(q),
        }

    if name == "search_site":
        return {
            "kind": "search",
            "source": str(args.get("site", "")),
            "query": q,
            "found": len(found),
            "url": None,
        }

    return {
        "kind": "search",
        "source": "the web",
        "query": q,
        "found": len(found),
        "url": None,
    }


def _cut(text: str, n: int = QUOTE_CHARS) -> str:
    """The first `n` characters of a text for the source card's quote, cut at a word."""
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def _results(res: list[dict]) -> str:
    """Search results as text for the model."""
    if not res:
        return "No results."
    return json.dumps(res, ensure_ascii=False)
