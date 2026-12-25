"""Which way a chat's web requests leave the house (chat/SPEC.md §12.3): the VPN for Uncensored, the normal way for the rest.

The profile decides, here and nowhere else. On the VPN way nothing may fall back to the home address: without settings the
tools answer an error, and the client has one road only, the VPN's proxy.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

VPN = ("uncensored",)          # profiles whose searches and pages go through the VPN
INSIDE = ("localhost", "local", "internal", "svc", "lan", "home", "arpa", "cedricschippers.dev")   # never asked through the VPN
NAME = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")


@dataclass
class Route:
    client: httpx.AsyncClient
    searxng: str
    options: dict              # extra arguments for tools.run_tool
    problem: str = ""          # why the web can't be used now; the tools are then not run at all


class _NoRoad(httpx.AsyncBaseTransport):
    """Refuses every request: what a VPN client gets when the VPN is not set up."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the VPN is not set up", request=request)


def by_name(host: str, port: Any = None) -> list[tuple]:
    """Stands in for socket.getaddrinfo in the public-address check on the VPN way, without a name lookup: a lookup would tell
    the home provider which site is visited. The VPN's side looks the name up. An address in the link itself is returned as it
    is, so the check still judges it; names inside the home, and odd spellings of an address (127.1, 0x7f.1), raise OSError."""
    name = host.lower().rstrip(".")
    try:
        return [(0, 0, 0, "", (str(ipaddress.ip_address(name)), 0))]
    except ValueError:
        pass
    try:
        labels = name.encode("idna").decode("ascii").split(".")
    except UnicodeError as e:
        raise OSError("not a site name") from e
    ascii_name = ".".join(labels)
    if (len(labels) < 2 or not all(NAME.fullmatch(x) for x in labels) or re.match(r"[0-9]", labels[-1])
            or any(ascii_name == d or ascii_name.endswith("." + d) for d in INSIDE)):
        raise OSError("not a public site name")
    return [(0, 0, 0, "", ("1.1.1.1", 0))]         # any public address: "this name may be asked"


async def _anonymous(request: httpx.Request) -> None:
    """The same name tag from home and through the VPN would let a site link the two: no "Dewdrop" and no PubMed key here."""
    request.headers["User-Agent"] = "Mozilla/5.0 (compatible)"
    if request.url.host.endswith("ncbi.nlm.nih.gov"):
        request.url = request.url.copy_remove_param("tool").copy_remove_param("api_key")


def for_profile(profile: str, settings: Any) -> Route:
    """The way out for a chat with this profile. The caller closes `client`."""
    if profile not in VPN:
        return Route(httpx.AsyncClient(), getattr(settings, "SEARXNG_URL", ""), {})
    search, proxy = settings.VPN_SEARXNG_URL.strip(), settings.VPN_PROXY_URL.strip()
    options = {"resolve": by_name}
    try:
        if not search or not proxy:
            raise ValueError
        at = urlsplit(search)
        if at.scheme not in ("http", "https") or not at.hostname:
            raise ValueError
        # Everything goes to the proxy, except the search server itself: it is inside the cluster, where the proxy can't go.
        inside = f"{at.scheme}://{at.netloc.rpartition('@')[2]}"
        client = httpx.AsyncClient(trust_env=False, event_hooks={"request": [_anonymous]},
                                   transport=httpx.AsyncHTTPTransport(proxy=proxy, trust_env=False),
                                   mounts={inside: httpx.AsyncHTTPTransport(trust_env=False)})
    except (ValueError, httpx.InvalidURL):
        return Route(httpx.AsyncClient(trust_env=False, transport=_NoRoad()), "", options,
                     "the web is off for this profile: its VPN is not set up")
    return Route(client, search, options)
