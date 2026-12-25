"""Judging a site name without looking it up, for traffic that goes through the VPN. Used by Dewdrop and its browser service."""
from __future__ import annotations

import ipaddress
import re
from typing import Any

INSIDE = ("localhost", "local", "internal", "svc", "lan", "home", "arpa", "cedricschippers.dev")   # never asked through the VPN
NAME = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?<!-)")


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
