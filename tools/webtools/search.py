"""Searching the web through SearXNG, a search engine that we host ourselves."""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from .errors import ToolError
from .pages import USER_AGENT


def within(host: str, domain: str) -> bool:
    """True when `host` is `domain` or a part of it: www.rivm.nl is within rivm.nl, notrivm.nl is not."""
    host, domain = host.lower().rstrip("."), domain.lower().strip(".")
    return host == domain or host.endswith("." + domain)


async def web_search(client: httpx.AsyncClient, searxng_url: str, query: str, site: str | None = None, n: int = 5, *,
                     https_only: bool = False, user_agent: str = USER_AGENT) -> list[dict]:
    """The best `n` results: [{"title", "url", "snippet"}]. `site` limits the search to one domain.

    Raises ToolError when the search engine is not set up or does not answer. No results is an empty list.
    """
    if not searxng_url:
        raise ToolError("web search is not set up (SEARXNG_URL is empty)")
    try:
        response = await client.get(
            searxng_url.rstrip("/") + "/search",
            params={"q": f"site:{site} {query}" if site else query, "format": "json"},
            headers={"User-Agent": user_agent}, timeout=20)
        if response.status_code != 200:
            raise ToolError(f"search answered {response.status_code}")
        found = response.json().get("results", [])
    except (httpx.HTTPError, ValueError) as e:                  # ValueError: the answer was not JSON
        raise ToolError(f"search failed ({type(e).__name__})") from e

    schemes = ("https://",) if https_only else ("http://", "https://")
    results: list[dict] = []
    for item in found:
        url = item.get("url") or ""
        if not url.startswith(schemes):
            continue
        # A search engine treats "site:" as a wish. We do not.
        if site and not within(urlsplit(url).hostname or "", site):
            continue
        results.append({"title": (item.get("title") or url)[:200], "url": url, "snippet": (item.get("content") or "")[:300]})
        if len(results) >= n:
            break
    return results
