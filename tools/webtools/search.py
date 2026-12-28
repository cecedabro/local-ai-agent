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


async def _found(client: httpx.AsyncClient, searxng_url: str, user_agent: str, **params: str) -> list[dict]:
    """What our search engine answers, as it gives it. Raises ToolError when it is not set up or does not answer."""
    if not searxng_url:
        raise ToolError("web search is not set up (SEARXNG_URL is empty)")
    try:
        response = await client.get(searxng_url.rstrip("/") + "/search", params={**params, "format": "json"}, headers={"User-Agent": user_agent}, timeout=20)
        if response.status_code != 200:
            raise ToolError(f"search answered {response.status_code}")
        found = response.json().get("results", [])
    except (httpx.HTTPError, ValueError, AttributeError) as e:  # ValueError: the answer was not JSON
        raise ToolError(f"search failed ({type(e).__name__})") from e
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


async def web_search(client: httpx.AsyncClient, searxng_url: str, query: str, site: str | None = None, n: int = 5, *,
                     https_only: bool = False, user_agent: str = USER_AGENT) -> list[dict]:
    """The best `n` results: [{"title", "url", "snippet"}]. `site` limits the search to one domain.

    Raises ToolError when the search engine is not set up or does not answer. No results is an empty list.
    """
    found = await _found(client, searxng_url, user_agent, q=f"site:{site} {query}" if site else query)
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


async def picture_search(client: httpx.AsyncClient, searxng_url: str, query: str, n: int = 12, *, user_agent: str = USER_AGENT) -> list[dict]:
    """The best `n` pictures: [{"title", "url" (the page it is on), "picture", "small"}]; "small" is the search engine's own small copy, or "".

    Always with the search engines' strictest filter: nobody has looked at these pictures.
    """
    results: list[dict] = []
    for item in await _found(client, searxng_url, user_agent, q=query, categories="images", safesearch="2"):
        page, picture, small = ("https:" + u if u.startswith("//") else u for u in (str(item.get(k) or "") for k in ("url", "img_src", "thumbnail_src")))
        good = [u for u in (picture, small) if u.startswith(("http://", "https://"))]
        if not good or not page.startswith(("http://", "https://")) or any(r["picture"] == good[0] for r in results):
            continue
        results.append({"title": " ".join(str(item.get("title") or "").split())[:200] or urlsplit(page).hostname or page, "url": page, "picture": good[0], "small": good[1] if len(good) > 1 else ""})
        if len(results) >= n:
            break
    return results
