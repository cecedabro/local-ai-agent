"""The gate (SPEC §18): Dewdrop is public on the internet, but only browsers that hold a device cookie see it.

Everything else gets ONE fixed "this page is private" page: same status, same body, same headers for every path and
every reason (no cookie, revoked device, unknown path, a used or expired link). The ways in:

- an invite link (`/invite#<token>`): the locked page's script posts the token to `POST /api/enter`; a valid invite
  gives a short-lived invite cookie that opens only the invite page and `POST /api/invites/accept`, which creates the
  account AND a device;
- a device link (`/#<token>`, made with `python -m coder.cli device-link <user>`): one use, gives a device cookie for
  an existing account, which then signs in as usual;
- a session from before the gate: the browser is enrolled on its next visit (no one is locked out by the rollout).

Kept out of the agent's hands (security code, human-owned).
"""
from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from fastapi import Request, Response

from . import assets

COOKIE = "dewdrop_device"
INVITE_COOKIE = "dewdrop_invite"
DEVICE_DAYS = 365            # a device not seen for a year needs a new link
TOUCH_EVERY = 6 * 3600       # seconds between last_seen updates (and cookie refreshes)
INVITE_COOKIE_SECONDS = 3600
LINK_HOURS = 48              # device links (invites keep their 7 days, SPEC §3)

# Reachable without a device: the locked page needs its stylesheets, script and icons, and a phone asks for the icon
# and manifest before anything else. The code is public on GitHub, so these reveal nothing.
PUBLIC_PREFIXES = ("/static/",)
PUBLIC_PATHS = frozenset({"/manifest.json", "/apple-touch-icon.png", "/favicon.ico"})
ENTER_PATH = "/api/enter"
INVITE_PATHS = frozenset({("GET", "/invite"), ("POST", "/api/invites/accept"), ("POST", "/api/channel"), ("POST", "/api/sealed")})

LOCKED_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
              "manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
LOCKED_HEADERS = {
    "content-security-policy": LOCKED_CSP,
    "cache-control": "no-store",
    "x-robots-tag": "noindex, nofollow",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}
_LOCKED_BODY = (Path(__file__).parent / "templates" / "locked.html").read_bytes().replace(b"{{ v }}", assets.V.encode())


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def plausible(raw: object) -> bool:
    """Tokens are url-safe base64 of 24 (invites) or 32 bytes (devices); anything else is not looked up."""
    return isinstance(raw, str) and 20 <= len(raw) <= 100 and all(c.isalnum() or c in "-_" for c in raw)


def locked() -> Response:
    return Response(_LOCKED_BODY, status_code=404, media_type="text/html; charset=utf-8", headers=dict(LOCKED_HEADERS))


def from_inside_cluster(request: Request) -> bool:
    """The kubelet probes the pod directly; anything that came through the tunnel carries forwarding headers."""
    h = request.headers
    return not any(k in h for k in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip", "forwarded", "cf-ray"))


def set_device_cookie(resp: Response, raw: str, secure: bool) -> None:
    # Lax, not Strict: a phone that opens Dewdrop from a link in another app must still be let in.
    resp.set_cookie(COOKIE, raw, max_age=DEVICE_DAYS * 24 * 3600, httponly=True, samesite="lax", path="/",
                    secure=secure)


def set_invite_cookie(resp: Response, raw: str, secure: bool) -> None:
    resp.set_cookie(INVITE_COOKIE, raw, max_age=INVITE_COOKIE_SECONDS, httponly=True, samesite="strict", path="/",
                    secure=secure)


def device_label(request: Request) -> str:
    """A hint for the device list ("iPhone · Safari"), from the User-Agent; never used for a decision."""
    ua = request.headers.get("user-agent", "")
    os_ = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS", "Mac"),
                               ("Windows", "Windows"), ("Linux", "Linux")) if k in ua), "")
    br = next((n for k, n in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("CriOS", "Chrome"),
                              ("Safari/", "Safari")) if k in ua), "")
    return " · ".join(p for p in (os_, br) if p)


class Gate:
    """Decides, per request, whether it may reach the app. Used by the middleware in app.py."""

    def __init__(self, db, secure_cookies: bool) -> None:
        self.db = db
        self.secure = secure_cookies

    def device(self, request: Request) -> dict | None:
        raw = request.cookies.get(COOKIE, "")
        if not plausible(raw):
            return None
        return self.db.find_device(token_hash(raw), DEVICE_DAYS)

    def enrol_legacy(self, request: Request) -> tuple[dict, str] | None:
        """A browser signed in before the gate existed gets a device now; its session is tied to that device, so
        revoking the device also ends the session and the browser cannot enrol again."""
        sid = request.cookies.get("coder_session", "")
        if not sid:
            return None
        sess = self.db.legacy_session(token_hash(sid))
        if sess is None:
            return None
        raw = new_token()
        device_id = self.db.add_device(sess["username"], token_hash(raw), "session", device_label(request))
        self.db.bind_session(sess["id_hash"], device_id)
        return {"id": device_id, "username": sess["username"]}, raw

    def invite_open(self, request: Request) -> bool:
        raw = request.cookies.get(INVITE_COOKIE, "")
        return plausible(raw) and self.db.open_invite(token_hash(raw))
