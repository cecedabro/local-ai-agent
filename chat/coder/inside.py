"""The hops inside the homelab (chat/ENCRYPTION.md, "Inside the homelab"): Dewdrop talks to the gateway, the search engines and the browsers over TLS and accepts
only certificates of the homelab's own authority. HOME_CA is the file with that authority; without it (tests, local development) nothing changes. Human-owned."""
from __future__ import annotations

import ssl
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import httpx

ADDRESSES = ("GATEWAY_URL", "STATUS_URL", "SEARXNG_URL", "VPN_SEARXNG_URL", "BROWSER_URL", "BROWSER_VPN_URL")


@lru_cache(maxsize=4)
def _only(ca: str) -> ssl.SSLContext:
    """Trusts this authority and no other: a certificate from the outside world is worth nothing in here."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=ca)
    return ctx


def check(settings: Any) -> None:
    """With an authority every address inside must be https: a plain one is a mistake, and Dewdrop does not start with it."""
    if not settings.HOME_CA:
        return
    _only(settings.HOME_CA)
    plain = [a for a in ADDRESSES if getattr(settings, a).strip() and urlsplit(getattr(settings, a).strip()).scheme != "https"]
    if plain:
        raise ValueError(f"HOME_CA is set, so these must be https addresses: {', '.join(plain)}")


def verify(settings: Any) -> ssl.SSLContext | bool:
    """What httpx takes as `verify` for an address inside the homelab."""
    ca = getattr(settings, "HOME_CA", "")
    return _only(ca) if ca else True


def web(settings: Any) -> httpx.AsyncClient:
    """A client for the open web that also asks our own search engine."""
    at = urlsplit(getattr(settings, "SEARXNG_URL", "") or "")
    if not getattr(settings, "HOME_CA", "") or not at.hostname:
        return httpx.AsyncClient()
    return httpx.AsyncClient(mounts={f"{at.scheme}://{at.netloc.rpartition('@')[2]}": httpx.AsyncHTTPTransport(verify=verify(settings))})
