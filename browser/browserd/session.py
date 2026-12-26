"""One browser: a Chromium of its own for one person and one way out (home or VPN). Human-owned (security code).

`control` says who has the hands: "model" (only `act`, within rules.py) or "user" (only `input`, no rules). Never both: while the user is logging in,
the model can do nothing and gets nothing of the page. The model never gets cookies, passwords or what is typed in a field.
Nothing is written to disk by this program; the logins (`state`) go to Dewdrop, which stores them encrypted.
"""
from __future__ import annotations

import asyncio
import base64
import json
import secrets
import time
from pathlib import Path
from typing import Any

from playwright.async_api import Error as PageError, Page, Playwright, Request, Route

from . import rules
from .proxy import Door

INFO = (Path(__file__).parent / "info.js").read_text().strip()
READ = (Path(__file__).parent / "page.js").read_text().replace("INFO;", f"{INFO};", 1).split("\n", 1)[1]
PART = 6000                    # characters of a page that the model gets at once
TABS = 5
FRAME = 0.05                   # at most 20 pictures a second
PACE = 2.0                     # seconds between two actions of the model that can open a page: a site is not a race track
REFUSED, REST = {403, 429}, 10 * 60      # a site that says no is left alone by the model for this long
KEYS = {"Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"}
ARGS = ["--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-background-networking", "--disable-sync",
        "--no-first-run", "--disable-dev-shm-usage"]


class Stop(Exception):
    """An action that did not work, in words for the model."""


class Session:
    def __init__(self, way: str, door: Door) -> None:
        self.way, self.door = way, door
        self.control = "model"
        self.used = time.monotonic()
        self.sites: list[str] = []             # the sites the user allowed, as of the last action
        self.seen: set[str] = set()            # sites the model has read in this answer
        self.pending = ""                      # an address that waits for the user's yes for its site
        self.approved = False                  # may a form be sent now
        self.sent_blocked = False
        self.ask: tuple[str, str] | None = None
        self.views: list[tuple[int, Any]] = [] # (first number, handle of {nodes}) per frame of the last view
        self.last_page = 0.0                   # when the model last did something that can open a page
        self.refused: dict[str, float] = {}    # site -> when it said no
        self.busy = asyncio.Lock()
        self.pages: list[Page] = []
        self.frame, self.frame_no = b"", 0
        self.new_frame = asyncio.Condition()
        self._due = 0                          # pictures to confirm once someone looks: Chromium sends only a few ahead of that
        self._pace = asyncio.Lock()
        self.lookers = 0
        self._casting = asyncio.Lock()
        self.flying: dict[Any, float] = {}     # what the page is fetching -> since when
        self._cdp: Any = None
        self._cdp_page: Page | None = None
        self.size = {"width": 1100, "height": 760}

    # ------------------------------------------------------------------ start and end
    async def start(self, pw: Playwright, state: dict | None, sandbox: bool, path: str | None) -> None:
        self.browser = await pw.chromium.launch(headless=True, args=ARGS, chromium_sandbox=sandbox, executable_path=path,
                                                proxy={"server": f"http://127.0.0.1:{self.door.port}"})
        home = self.way == "home"
        self.context = await self.browser.new_context(
            storage_state=state or None, viewport=self.size, accept_downloads=False, service_workers="block",
            locale="nl-NL" if home else "en-US", timezone_id="Europe/Amsterdam" if home else "UTC")
        self.context.set_default_timeout(10_000)
        await self.context.route("**/*", self._route)
        self.context.on("page", self._adopt)
        self.context.on("response", self._answered)
        self.context.on("request", self._fetching)
        for over in ("requestfinished", "requestfailed"):
            self.context.on(over, lambda r: self.flying.pop(r, None))
        await self.context.new_page()

    def _fetching(self, r: Request) -> None:
        if r.resource_type in ("document", "xhr", "fetch"):
            self.flying[r] = time.monotonic()

    def _answered(self, r: Any) -> None:
        """Remember which site refused a page, and forget it when it lets us in again (the user may have solved it)."""
        try:
            if r.request.is_navigation_request() and r.frame.parent_frame is None:
                site = rules.host_of(r.url)
                if r.status in REFUSED:
                    self.refused[site] = time.monotonic()
                else:
                    self.refused.pop(site, None)
        except PageError:
            pass

    def _resting(self, url: str) -> None:
        if time.monotonic() - self.refused.get(rules.host_of(url), -REST) < REST:
            raise Stop("this site refuses the browser for now, which usually passes. Don't try again in this answer: tell the user, who can try later or "
                       "take over the browser")

    async def close(self) -> None:
        try:
            await asyncio.wait_for(self.browser.close(), 10)
        except (PageError, asyncio.TimeoutError):
            pass
        await self.door.stop()

    async def state(self) -> dict:
        return await self.context.storage_state(indexed_db=True)

    @property
    def page(self) -> Page:
        if not self.pages:
            raise Stop("the browser has no open page")
        return self.pages[-1]

    def _adopt(self, page: Page) -> None:
        """A new tab becomes the one that is shown; closing it goes back to the one before."""
        self.pages.append(page)
        page.on("close", lambda p: self.pages.remove(p) if p in self.pages else None)
        page.on("dialog", lambda d: asyncio.ensure_future(self._dialog(d)))
        if len(self.pages) > TABS:
            asyncio.ensure_future(self.pages[0].close())

    @staticmethod
    async def _dialog(dialog: Any) -> None:
        try:
            await (dialog.accept() if dialog.type == "beforeunload" else dialog.dismiss())
        except PageError:
            pass

    async def _route(self, route: Route, request: Request) -> None:
        """The second lock, behind rules.py: with the model at the wheel no page of another site opens and no form is sent without a yes."""
        try:
            if self.control == "model" and request.is_navigation_request():
                try:
                    top = request.frame.parent_frame is None
                except PageError:                      # a tab that is only just opening
                    top = True
                if top and request.url != "about:blank":
                    if not rules.on_site(request.url, self.sites):
                        self.pending = request.url if request.method == "GET" else ""
                        return await route.abort("aborted")
                    if request.method != "GET" and not self.approved:
                        self.sent_blocked = True
                        return await route.abort("aborted")
            await route.continue_()
        except PageError:
            pass

    # ------------------------------------------------------------------ the model's side
    async def act(self, body: dict) -> dict:
        """{"view": …} when it worked, {"needs": {"kind": "site" | "action" | "control", …}} when the user has to do something first,
        {"error": …} when it can't."""
        async with self.busy:
            self.used = time.monotonic()
            if self.control != "model":
                return {"needs": {"kind": "control"}}
            self.sites = [str(s) for s in body.get("sites") or []]
            if body.get("first"):
                self.seen = set()
            self.pending, self.approved, self.sent_blocked = self.pending if body.get("action") == "resume" else "", False, False
            try:
                if body.get("action") not in ("read", "find", "scroll"):
                    await asyncio.sleep(max(0.0, self.last_page + PACE - time.monotonic()))
                    self.last_page = time.monotonic()
                needs = await self._do(str(body.get("action") or ""), body)
                if needs:
                    return {"needs": needs}
                for last in (False, False, True):          # a page that moves on while we read it: read again, never act again
                    await self._settle()
                    try:
                        return await self._view(int(body.get("part") or 1), str(body.get("text") or "")[:200] if body.get("action") == "find" else "")
                    except PageError:
                        if last:
                            raise
            except Stop as e:
                return {"error": str(e)}
            except (PageError, asyncio.TimeoutError):
                if self.control != "model":
                    return {"needs": {"kind": "control"}}
                if self.pending:
                    return self._site(self.pending)
                return {"error": "the page did not react or did not load"}
            finally:
                self.approved = False

    def _site(self, url: str) -> dict:
        return {"needs": {"kind": "site", "site": rules.host_of(url)}}

    async def _do(self, action: str, body: dict) -> dict | None:
        page = self.page
        if action == "open":
            url = str(body.get("url") or "")
            url = url if "://" in url else "https://" + url
            if not rules.host_of(url):
                raise Stop("this is not a web address")
            if not rules.on_site(url, self.sites):
                self.pending = url
                return self._site(url)["needs"]
            await self._goto(url)
            return None
        if action == "resume":
            if self.pending:
                url, self.pending = self.pending, ""
                if not rules.on_site(url, self.sites):
                    self.pending = url
                    return self._site(url)["needs"]
                await self._goto(url)
            return None
        if page.url != "about:blank" and not rules.on_site(page.url, self.sites):
            return self._site(page.url)["needs"]
        if action in ("read", "find"):
            return None
        if action == "back":
            await page.go_back(wait_until="commit")
            return None
        if action == "scroll":
            await page.mouse.move(self.size["width"] / 2, self.size["height"] / 2)
            await page.mouse.wheel(0, self.size["height"] * (-3 if body.get("up") else 3))
            return None
        if action in ("click", "fill", "select"):
            return await self._use(action, body)
        raise Stop("this action does not exist")

    async def _goto(self, url: str) -> None:
        self._resting(url)
        await self.page.goto(url, wait_until="commit", timeout=25_000)

    async def _element(self, number: Any) -> Any:
        try:
            n = int(number)
        except (TypeError, ValueError):
            raise Stop("give the number of an element from the page") from None
        for start, count, handle in reversed(self.views):
            if start <= n < start + count:
                el = (await handle.evaluate_handle("(r, i) => r.nodes[i]", n - start)).as_element()
                if el and await el.evaluate("e => e.isConnected"):
                    return el
        raise Stop("that number is not on the page any more; read the page again")

    async def _use(self, action: str, body: dict) -> dict | None:
        el = await self._element(body.get("element"))
        info = await el.evaluate(INFO)
        text, enter = str(body.get("text") or "")[:4000], bool(body.get("enter"))
        if action == "fill":
            verdict = rules.fill(info, text, enter, self.seen <= {rules.host_of(self.page.url)})
        elif action == "select" and info["kind"] != "select":
            raise Stop("this is not a list to choose from")
        else:
            verdict = rules.click(info)
        if verdict not in (rules.OK, rules.ASK):
            raise Stop(verdict)
        if verdict == rules.ASK:
            # The yes counts once, for exactly this: same page, same element, same text.
            what = json.dumps([self.page.url, action, info, text, enter], sort_keys=True)
            if not (self.ask and secrets.compare_digest(self.ask[0], str(body.get("approval") or "")) and self.ask[1] == what):
                self.ask = (secrets.token_urlsafe(16), what)
                return {"kind": "action", "token": self.ask[0], "site": rules.host_of(self.page.url), "do": action, "enter": enter,
                        "name": info["name"][:120] or info["kind"], "text": text}
            self.ask, self.approved = None, True
        if action == "fill":
            await el.fill(text)
            if enter:
                await el.press("Enter", no_wait_after=True)
        elif action == "select":
            await el.select_option(label=text)
        else:
            await el.click(no_wait_after=True)
        return None

    async def _settle(self) -> None:
        """Until the page is quiet, at most a few seconds: nothing on its way that could fill it, and the same content for a moment. Waiting for
        a silent network instead always took the full time, because advertisements never stop."""
        await asyncio.sleep(0.15)
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=12_000)
        except PageError:
            pass
        end, before, since = time.monotonic() + 3, None, time.monotonic()
        while (now := time.monotonic()) < end:
            try:
                looks = await self.page.evaluate("() => [location.href, document.getElementsByTagName('*').length, (document.body?.textContent || '').length]")
            except PageError:                                                      # it is moving on
                looks = None
            if looks != before or looks is None or any(now - t < 2 for t in self.flying.values()):
                before, since = looks, now
            elif now - since >= 0.35:
                break
            await asyncio.sleep(0.1)
        self.flying = {r: t for r, t in self.flying.items() if now - t < 60}

    @staticmethod
    def _about(text: str, what: str) -> str:
        """The lines of a page with these words, each with the line after it (often the price or the button)."""
        words, lines = what.lower().split(), text.split("\n")
        for enough in (all, any):                          # all words in one line, else any of them
            hits = [i for i, line in enumerate(lines) if words and enough(w in line.lower() for w in words)][:40]
            if hits:
                keep = sorted({j for i in hits for j in (i, i + 1) if j < len(lines)})
                return "\n".join(lines[j] for j in keep)[:PART]
        return ""

    async def _view(self, part: int, find: str = "") -> dict:
        if self.control != "model":
            return {"needs": {"kind": "control"}}
        if self.pending:
            return self._site(self.pending)
        page = self.page
        if page.url in ("about:blank", ""):
            raise Stop("no page is open yet; open one first")
        if page.url.startswith("chrome-error:"):
            raise Stop("this site can't be reached")
        if not rules.on_site(page.url, self.sites):      # a redirect to another site: nothing of it goes to the model yet
            return self._site(page.url)
        self._resting(page.url)
        texts, views, n = [], [], 1
        for frame in page.frames[:12]:
            if frame.is_detached() or (frame is not page.main_frame and not rules.on_site(frame.url, self.sites)):
                continue
            try:
                handle = await frame.evaluate_handle(READ, n)
                count, text = await handle.evaluate("r => [r.nodes.length, r.text]")
            except PageError:
                if frame is page.main_frame:
                    raise
                continue
            views.append((n, count, handle))
            texts.append(text)
            n += count
        if self.control != "model" or not rules.on_site(page.url, self.sites):       # it changed while we were reading
            return {"needs": {"kind": "control"}} if self.control != "model" else self._site(page.url)
        self.views = views
        self.seen.add(rules.host_of(page.url))
        text = "\n".join(t for t in texts if t)
        if find:
            text = self._about(text, find) or f"Nothing on this page about \u201c{find}\u201d. Use browser_read to see the page."
        parts = max(1, -(-len(text) // PART))
        part = min(max(part, 1), parts)
        note = "A form was not sent: that needs a click on its button, which the user is asked about." if self.sent_blocked else ""
        try:
            if any([await f.locator("input[type=password]:visible").count() for f in page.frames[:12] if not f.is_detached()]):
                note = (note + " This page asks for a login. If that is needed, call browser_login now. Never ask for a user name, password or code in "
                        "the chat, and never fill them in.").strip()
        except PageError:
            pass
        return {"view": {"url": page.url, "site": rules.host_of(page.url), "title": (await page.title())[:200], "part": part, "parts": parts,
                         "text": text[(part - 1) * PART:part * PART], "note": note}}

    # ------------------------------------------------------------------ the user's side
    async def take(self, who: str) -> None:
        self.control, self.used = who, time.monotonic()
        self.pending, self.ask, self.approved = "", None, False

    async def input(self, events: list) -> None:
        """Mouse, keys and text of the user. Only while they have control."""
        if self.control != "user":
            raise Stop("take over first")
        self.used = time.monotonic()
        page = self.page
        for e in events[:200]:
            t, x, y = e.get("t"), float(e.get("x") or 0), float(e.get("y") or 0)
            try:
                if t == "move":
                    await page.mouse.move(x, y)
                elif t == "down":
                    await page.mouse.move(x, y)
                    await page.mouse.down()
                elif t == "up":
                    await page.mouse.move(x, y)
                    await page.mouse.up()
                elif t == "wheel":
                    await page.mouse.move(x, y)
                    await page.mouse.wheel(float(e.get("dx") or 0), float(e.get("dy") or 0))
                elif t == "text":
                    await page.keyboard.insert_text(str(e.get("text") or "")[:4000])
                elif t == "key" and e.get("key") in KEYS:
                    await page.keyboard.press(e["key"])
                elif t == "go":
                    url = str(e.get("url") or "").strip()
                    url = url if "://" in url else "https://" + url
                    if not url.startswith(("http://", "https://")) or not rules.host_of(url):
                        raise Stop("this is not a web address")
                    await page.goto(url, wait_until="commit", timeout=25_000)
                elif t == "back":
                    await page.go_back(wait_until="commit")
                elif t == "reload":
                    await page.reload(wait_until="commit")
                elif t == "close_tab" and len(self.pages) > 1:
                    await page.close()
                    page = self.page
            except (PageError, asyncio.TimeoutError) as err:
                if t == "go":
                    raise Stop("this site can't be reached") from err

    async def resize(self, width: int, height: int) -> None:
        size = {"width": min(max(width, 320), 1440), "height": min(max(height, 320), 1000)}
        if size == self.size:
            return                                                                 # the page would lay itself out again for nothing
        self.size = size
        for p in list(self.pages):
            await p.set_viewport_size(self.size)
        self._cdp_page = None                                                      # a new stream in the new size

    async def _cast(self) -> None:
        page = self.page
        if self._cdp_page is page:
            await self._confirm()                                                  # pictures come only as fast as someone looks
            return
        if self._cdp:
            try:
                await self._cdp.detach()
            except PageError:
                pass
        self._cdp, self._cdp_page, self._due = await self.context.new_cdp_session(page), page, 0
        cdp = self._cdp
        cdp.on("Page.screencastFrame", lambda p: asyncio.ensure_future(self._got(cdp, p)))
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 60, "maxWidth": self.size["width"], "maxHeight": self.size["height"]})

    async def _got(self, cdp: Any, params: dict) -> None:
        if cdp is not self._cdp:
            return
        async with self.new_frame:
            self.frame, self.frame_no = base64.b64decode(params["data"]), self.frame_no + 1
            self.new_frame.notify_all()
        async with self._pace:                                                     # one by one: they come a few at a time
            await asyncio.sleep(FRAME)
        if cdp is self._cdp:
            self._cast_id, self._due = params["sessionId"], self._due + 1
            if self.lookers:                                                       # someone waits already: the next one may come
                await self._confirm()

    async def _confirm(self) -> None:
        while self._due:
            self._due -= 1
            try:
                await self._cdp.send("Page.screencastFrameAck", {"sessionId": self._cast_id})
            except PageError:
                pass

    async def look(self, after: int, wait: float) -> tuple[int, bytes] | None:
        """The newest picture of the page, once it is newer than number `after`; None when nothing changed for `wait` seconds. The panel has a few
        of these waiting at once, so the next picture never has to wait for a question to come from far."""
        self.lookers += 1
        try:
            async with self._casting:
                await self._cast()
            async with self.new_frame:
                await asyncio.wait_for(self.new_frame.wait_for(lambda: self.frame_no > after), wait)
        except (asyncio.TimeoutError, PageError):
            if self.frame_no <= after:
                return None
        finally:
            self.lookers -= 1
        return self.frame_no, self.frame

    async def about(self) -> dict:
        url = self.pages[-1].url if self.pages else ""
        return {"control": self.control, "url": "" if url == "about:blank" else url, "site": rules.host_of(url), "tabs": len(self.pages), **self.size}


