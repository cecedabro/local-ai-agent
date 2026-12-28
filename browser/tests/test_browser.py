"""The browser service with a real Chromium and made-up sites on this machine. Run: make -C browser test"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
import uvicorn
from PIL import Image

from browserd import rules
from browserd.app import create_app
from browserd.proxy import Door

KEY = "k" * 32
SID = "a" * 32
PUBLIC = "93.184.216.34"

SHOP = """<title>Shop</title><h1>Bikes</h1><form action="/find"><input name="q" placeholder="Zoek een fiets"><button>Zoeken</button></form>
<a href="/bike">Blue bike</a> <a href="http://other.example/x">Other shop</a> <a href="/jump">Jump</a> <a href="/logout">Weg</a>
<button id="b" onclick="document.title='bid done'">Plaats bod</button><button onclick="document.getElementById('m').hidden=false">Toon meer</button><p id="m" hidden>More text</p>
<form method="post" action="/order"><input name="address" placeholder="Straat"><input type="password" name="pw" value="hunter2"><button>OK</button></form>
<p style="opacity:0">invisible order</p><div style="display:none">hidden order</div>
<iframe src="http://ads.example/ad"></iframe><p>END</p>"""
PAGES = {"/": SHOP, "/bike": "<title>Bike</title>Blue bike, 100 euro", "/find": "<title>Found</title>Three bikes", "/ad": "AD TEXT",
         "/x": "<title>Other</title>Other shop text", "/in": "<title>In</title>Welcome back", "/login":
         '<title>Login</title><form method="post" action="/dologin"><input id="u" name="u" autofocus><input id="p" type="password" name="p"><button>Log in</button></form>',
         "/inside": "<title>t</title><script>fetch('http://127.0.0.1:%d/v1/x').then(()=>document.title='GOT IN',()=>document.title='kept out')</script>x",
         "/form": "<title>Form</title><style>*{font:40px monospace;margin:0;outline:0;caret-color:transparent}</style><input id=a aria-label=mijn value='mine'><input type=search value='find'><textarea>note</textarea>",
         "/box": "<title>Box</title><style>body{margin:0;background:#fff}div{width:200px;height:200px;background:red}</style><div></div><p style='height:3000px'>x</p>",
         "/spin": "<title>Spin</title><p id=a>0</p><script>setInterval(()=>a.textContent=performance.now(),16)</script>",
         "/late": "<title>Late</title><p id=a>empty</p><script>fetch('/slow').then(r=>r.text()).then(t=>a.textContent=t)</script>", "/slow": "arrived late",
         "/noisy": "<title>Noisy</title>x<script>setInterval(()=>new Image().src='/ad?'+Math.random(),100)</script>",
         "/moves": "<title>Moves</title>first<script>let n=+(new URLSearchParams(location.search).get('n')||0);if(n<8)setTimeout(()=>location.href='/moves?n='+(n+1),150);else document.title='Arrived'</script>",
         "/auto": '<title>Auto</title><form method="post" action="/order"><input name="a" value="1"></form><script>setTimeout(()=>document.forms[0].submit(),200)</script>hi'}


class Site(BaseHTTPRequestHandler):
    asked: list = []

    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.9)
        path = self.path.split("?")[0]
        Site.asked.append(("GET", self.headers.get("Host"), self.path, self.headers.get("Cookie") or ""))
        if path == "/jump":
            self.send_response(302)
            self.send_header("Location", "http://other.example/x")
            self.end_headers()
            return
        body = PAGES.get(path, "nothing").encode()
        self.send_response(403 if path == "/no" else 200)
        if path == "/tracked":
            self.send_header("Set-Cookie", "track=1; Path=/")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        got = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        Site.asked.append(("POST", self.headers.get("Host"), self.path, got))
        self.send_response(303)
        self.send_header("Location", "/in")
        self.send_header("Set-Cookie", "login=yes; Path=/; HttpOnly")
        self.end_headers()

    def log_message(self, *a):
        pass


class TestDoor(Door):
    """Every *.example name is "public" and is served by the site on this machine; everything else is judged as it really is."""
    __test__ = False

    async def _out(self, host, port):
        if host.endswith(".example"):
            return await asyncio.open_connection("127.0.0.1", TestDoor.site)
        return await super()._out(host, port)


@pytest.fixture(scope="module")
def service():
    site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    TestDoor.site = site.server_address[1]
    app = create_app({"BROWSER_KEY": KEY, "CHROMIUM_PATH": os.environ.get("CHROME_BIN", ""), "CHROMIUM_SANDBOX": os.environ.get("CHROMIUM_SANDBOX", "1")})
    app.state.door = lambda way: TestDoor()
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    PAGES["/inside"] = PAGES["/inside"] % port
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(15)
    site.shutdown()


@pytest.fixture()
def b(service):
    Site.asked.clear()
    with httpx.Client(base_url=service, headers={"Authorization": f"Bearer {KEY}"}, timeout=60) as c:
        class B:
            sites = ["shop.example"]

            def start(self, state=None):
                r = c.put(f"/v1/{SID}", json={"way": "home", "state": state})
                assert r.status_code == 200, r.text

            def act(self, action, **kw):
                return c.post(f"/v1/{SID}/act", json={"action": action, "sites": self.sites, **kw}).json()

            def see(self, action, **kw):
                r = self.act(action, **kw)
                assert "view" in r, r
                return r["view"]

            def do(self, what, **kw):
                return c.post(f"/v1/{SID}/{what}", json=kw)

            def number(self, view, name):
                line = view["text"][:view["text"].index(f'"{name}"')]
                return int(line[line.rindex("[") + 1:].split()[0])
            http = c
        x = B()
        x.start()
        yield x
        c.delete(f"/v1/{SID}")


def test_only_with_the_key(service):
    assert httpx.get(f"{service}/v1/{SID}").status_code == 401
    assert httpx.get(f"{service}/healthz").status_code == 200


def test_a_login_page_says_what_to_do(b):
    b.start()
    assert "browser_login" in b.act("open", url="http://shop.example/login")["view"]["note"]
    assert b.act("open", url="http://shop.example/bike")["view"]["note"] == ""


def test_a_page_that_keeps_moving(b):
    b.start()
    assert "view" in b.act("open", url="http://shop.example/moves")
    time.sleep(2)
    assert b.act("read")["view"]["title"] == "Arrived"


def test_a_site_that_says_no_is_left_alone(b):
    b.start()
    assert "refuses" in b.act("open", url="http://shop.example/no")["error"]
    before = len(Site.asked)
    assert "refuses" in b.act("open", url="http://shop.example/")["error"] and len(Site.asked) == before, "it does not knock again"
    b.http.post(f"/v1/{SID}/control", json={"to": "user"})                      # the user may try, and when it works the model may go on
    b.http.post(f"/v1/{SID}/input", json={"events": [{"t": "go", "url": "http://shop.example/"}]})
    b.http.post(f"/v1/{SID}/control", json={"to": "model"})
    assert b.act("read")["view"]["title"] == "Shop"


def test_pages_come_one_by_one(b):
    b.start()
    t = time.monotonic()
    for path in ("", "bike", "find"):
        b.act("open", url=f"http://shop.example/{path}")
    assert time.monotonic() - t > 4


def test_one_way_out(b):
    assert b.http.put(f"/v1/{'b' * 32}", json={"way": "vpn", "state": None}).status_code == 400


def test_reading_a_page(b):
    v = b.see("open", url="http://shop.example/")
    assert v["title"] == "Shop" and "Bikes" in v["text"] and "END" in v["text"]
    for hidden in ("invisible order", "hidden order", "hunter2", "AD TEXT"):
        assert hidden not in v["text"]


def test_finding_on_a_page(b):
    b.see("open", url="http://shop.example/")
    text = b.see("find", text="toon MEER")["text"]
    assert "Toon meer" in text and "Bikes" not in text
    b.see("click", element=b.number({"text": text}, "Toon meer"))
    assert "Nothing on this page" in b.see("find", text="zebra")["text"]
    assert b.act("find", text="", )["view"]["text"]


def test_links_and_search_are_free(b):
    v = b.see("open", url="http://shop.example/")
    assert "100 euro" in b.see("click", element=b.number(v, "Blue bike"))["text"]
    v = b.see("back")
    assert "Three bikes" in b.see("fill", element=b.number(v, "Zoek een fiets"), text="blauw", enter=True)["text"]
    assert any(a[2] == "/find?q=blauw" for a in Site.asked)
    v = b.see("open", url="http://shop.example/")
    assert "More text" in b.see("click", element=b.number(v, "Toon meer"))["text"]


def test_other_buttons_need_a_yes_for_exactly_that(b):
    v = b.see("open", url="http://shop.example/")
    n = b.number(v, "Plaats bod")
    ask = b.act("click", element=n)["needs"]
    assert ask["kind"] == "action" and ask["name"] == "Plaats bod" and ask["site"] == "shop.example"
    assert b.see("read")["title"] == "Shop"                                        # nothing happened yet
    assert "needs" in b.act("click", element=b.number(b.see("read"), "Weg"), approval=ask["token"])      # a yes for another thing
    n = b.number(b.see("read"), "Plaats bod")
    ask = b.act("click", element=n)["needs"]
    assert b.see("click", element=n, approval=ask["token"])["title"] == "bid done"
    assert "needs" in b.act("click", element=b.number(b.see("read"), "Plaats bod"), approval=ask["token"])       # counts once


def test_forms_and_secrets(b):
    v = b.see("open", url="http://shop.example/")
    assert "only the user" in b.act("fill", element=b.number(v, "pw"), text="x")["error"]
    assert b.act("fill", element=b.number(v, "Straat"), text="Dam 1")["needs"]["text"] == "Dam 1"
    ask = b.act("click", element=b.number(v, "OK"))["needs"]
    assert not [a for a in Site.asked if a[0] == "POST"]
    assert "Welcome" in b.see("click", element=b.number(v, "OK"), approval=ask["token"])["text"]
    Site.asked.clear()
    b.see("open", url="http://shop.example/auto")                                   # a page that sends a form by itself
    time.sleep(1)
    assert not [a for a in Site.asked if a[0] == "POST"]


def test_another_site_needs_a_yes_first(b):
    assert b.act("open", url="http://other.example/x")["needs"] == {"kind": "site", "site": "other.example"}
    assert not Site.asked
    v = b.see("open", url="http://shop.example/")
    assert b.act("click", element=b.number(v, "Other shop"))["needs"]["site"] == "other.example"
    assert not [a for a in Site.asked if a[1] == "other.example"]
    b.sites = ["shop.example", "other.example"]
    assert "Other shop text" in b.see("resume")["text"]
    b.sites = ["shop.example"]
    v = b.see("open", url="http://shop.example/")
    r = b.act("click", element=b.number(v, "Jump"))                                  # a redirect: seen only when it is there
    assert r == {"needs": {"kind": "site", "site": "other.example"}}


def test_text_does_not_go_from_one_site_to_another(b):
    b.sites = ["shop.example", "other.example"]
    b.see("open", url="http://other.example/x", first=True)
    v = b.see("open", url="http://shop.example/")
    assert b.act("fill", element=b.number(v, "Zoek een fiets"), text="secret from other")["needs"]["kind"] == "action"
    v = b.see("read", first=True)                                                    # a new answer starts clean
    b.see("fill", element=b.number(v, "Zoek een fiets"), text="blauw")


def test_the_user_logs_in_and_the_model_waits(b):
    b.see("open", url="http://shop.example/login")
    assert b.do("input", events=[{"t": "text", "text": "x"}]).status_code == 409      # not without taking over
    b.do("control", to="user")
    assert b.act("read") == {"needs": {"kind": "control"}}
    frame = b.http.get(f"/v1/{SID}/frame")
    assert frame.status_code == 200 and frame.content[:2] == b"\xff\xd8"
    r = b.do("input", events=[{"t": "text", "text": "cedric"}, {"t": "key", "key": "Tab"}, {"t": "text", "text": "geheim"}, {"t": "key", "key": "Enter"}])
    assert r.status_code == 200
    time.sleep(1)
    assert ("POST", "shop.example", "/dologin", "u=cedric&p=geheim") in Site.asked
    b.do("control", to="model")
    assert "Welcome back" in b.see("read")["text"]
    state = b.http.get(f"/v1/{SID}/state").json()                                     # the login survives a new browser
    assert state["cookies"][0]["name"] == "login"
    b.http.delete(f"/v1/{SID}")
    assert b.act("read")["error"] == "no such browser"
    b.start(state)
    b.see("open", url="http://shop.example/")
    assert Site.asked[-1][3] == "login=yes" or any(a[3] == "login=yes" for a in Site.asked)


def test_the_home_network_can_not_be_reached(b):
    b.sites = ["shop.example", "127.0.0.1", "localhost", "192.168.50.10", "agent-status.ai-agent.svc"]
    for url in ("http://127.0.0.1/", "http://localhost/", "http://192.168.50.10/", "http://agent-status.ai-agent.svc/", "http://shop.example:8080/"):
        b.act("open", url=url)
    assert b.see("open", url="http://shop.example/inside")["title"] == "kept out"
    b.do("control", to="user")
    assert b.do("input", events=[{"t": "go", "url": "file:///etc/passwd"}]).status_code == 409


def test_size_and_pictures(b):
    b.see("open", url="http://shop.example/")
    assert b.do("size", width=390, height=700).json()["width"] == 390
    first = b.http.get(f"/v1/{SID}/frame")
    n = int(first.headers["X-Frame"])
    assert b.http.get(f"/v1/{SID}/frame", params={"after": n + 50, "wait": 0.5}).status_code == 204


def test_a_few_can_wait_for_the_next_pictures(b):
    b.see("open", url="http://shop.example/spin")
    b.http.get(f"/v1/{SID}/frame")
    with ThreadPoolExecutor(3) as pool:
        t, got = time.monotonic(), []
        while time.monotonic() - t < 2:
            n = max(got, default=0)
            got += [int(r.headers["X-Frame"]) for r in pool.map(lambda i: b.http.get(f"/v1/{SID}/frame", params={"after": n + i, "wait": 2}), range(3)) if r.status_code == 200]
    assert 12 <= len(set(got)) <= 50, "smooth, but not more than 20 a second"


def test_reading_waits_for_what_is_on_its_way_and_no_longer(b):
    b.start()
    assert "arrived late" in b.act("open", url="http://shop.example/late")["view"]["text"]
    time.sleep(2)
    t = time.monotonic()
    b.act("open", url="http://shop.example/noisy")
    assert time.monotonic() - t < 1.8, "pictures that keep coming, such as advertisements, are not waited for"


@pytest.mark.parametrize("vpn", ["", "http://127.0.0.1:1"])
def test_the_door_refuses_what_is_not_public(vpn):
    async def ask(line):
        d = Door(vpn, resolve=lambda *a, **k: [(socket.AF_INET, 1, 6, "", (PUBLIC, 0)), (socket.AF_INET, 1, 6, "", ("10.0.0.5", 0))])
        await d.start()
        r, w = await asyncio.open_connection("127.0.0.1", d.port)
        w.write(line.encode() + b"\r\n\r\n")
        got = await r.read(20)
        w.close()
        await d.stop()
        return got
    for line in ("CONNECT 10.0.0.5:443 HTTP/1.1", "CONNECT mixed.example:443 HTTP/1.1" if not vpn else "CONNECT nas.home:443 HTTP/1.1",
                 "CONNECT site.example:22 HTTP/1.1", "GET http://127.0.0.1/ HTTP/1.1", "GET ftp://site.example/ HTTP/1.1", "nonsense"):
        assert b"403" in asyncio.run(ask(line)), line


def test_the_vpn_gets_the_name_and_home_looks_nothing_up():
    asked = []

    async def run():
        async def vpn(r, w):
            asked.append((await r.readuntil(b"\r\n\r\n")).split(b"\r\n")[0])
            w.write(b"HTTP/1.1 200 OK\r\n\r\nhello")
            await w.drain()
            w.close()
        server = await asyncio.start_server(vpn, "127.0.0.1", 0)
        d = Door(f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", resolve=lambda *a, **k: asked.append("LOOKUP"))
        await d.start()
        r, w = await asyncio.open_connection("127.0.0.1", d.port)
        w.write(b"CONNECT site.example:443 HTTP/1.1\r\n\r\n")
        got = await r.read(100)
        w.close()
        return got
    assert b"200" in asyncio.run(run())
    assert asked == [b"CONNECT site.example:443 HTTP/1.1"]


def el(**kw):
    return {"kind": "button", "type": "", "name": "", "href": "", "download": False, "method": "", "action": "", "submits": False, "search": False,
            "expands": False, "hints": "", **kw}


@pytest.mark.parametrize("name", ["Plaats bod", "Stuur bericht", "Verwijderen", "Buy now", "OK", "", "Alles accepteren", "Volgen", "Show and buy", "Inleveren", "Start poging", "Verwijder filters en account", "Koop nu, verwijder filters"])
def test_buttons_that_ask(name):
    assert rules.click(el(name=name)) == rules.ASK


@pytest.mark.parametrize("name", ["Zoeken", "Toon meer", "Volgende", "Weigeren", "Filters", "2", "×", "Menu", "Fietsen en Brommers, Verwijder filters", "Clear all filters"])
def test_buttons_that_only_look(name):
    assert rules.click(el(name=name)) == rules.OK


def test_a_number_may_be_filled_in():
    price = el(kind="field", hints="tot prijs")
    assert rules.fill(price, "500", False, True) == rules.OK
    for text, enter, one_site, more in (("500", True, True, {}), ("500", False, False, {}), ("1234567", False, True, {}), ("vijf", False, True, {}), ("500", False, True, {"method": "post"})):
        assert rules.fill({**price, **more}, text, enter, one_site) == rules.ASK
    assert rules.fill(el(kind="field", hints="pincode"), "1234", False, True) not in (rules.OK, rules.ASK)


def test_links():
    link = {"kind": "link"}
    assert rules.click(el(**link, name="Boeken", href="https://a.example/boeken")) == rules.OK
    assert rules.click(el(**link, name="Fiets te koop", href="https://a.example/1")) == rules.OK
    assert rules.click(el(**link, name="x", href="https://a.example/account/logout")) == rules.ASK
    assert rules.click(el(**link, name="Koop nu", href="https://a.example/1")) == rules.ASK
    assert rules.click(el(**link, name="Pay", href="javascript:pay()")) == rules.ASK
    assert "another program" in rules.click(el(**link, name="mail", href="mailto:a@b.example"))


def test_sites():
    assert rules.on_site("https://www.shop.example/a", ["shop.example"]) and rules.on_site("https://m.shop.example/", ["shop.example"])
    for url in ("https://notshop.example/", "https://shop.example.evil.example/", "file:///etc/passwd", "https://evil.example/@shop.example", ""):
        assert not rules.on_site(url, ["shop.example"])




# ---------------------------------------------------------------- searching, sites that were given, and what the model and the user see
FOUND = [{"title": "Blue <b>bike</b>", "url": "http://shop.example/bike", "snippet": "<script>alert(1)</script> 100 euro"}, {"title": "Other", "url": "http://other.example/x", "snippet": ""},
         {"title": "evil", "url": "javascript:alert(1)"}, "nonsense"]


def look(b, after=0, **kw):
    r = b.http.get(f"/v1/{SID}/frame", params={"after": after, "wait": 3, **kw})
    return r, json.loads(base64.b64decode(r.headers["X-Page"])) if r.status_code == 200 else {}


def until(b, good, **kw):
    """The first answer to the panel that is `good`."""
    n, seen, end = 0, [], time.monotonic() + 6
    while time.monotonic() < end:
        r, page = look(b, n, **kw)
        if r.status_code == 200:
            n = int(r.headers["X-Frame"])
            if good(r, page):
                return r, page
            seen.append((r.headers["content-type"], page))
    raise AssertionError(seen[-5:])


def test_our_own_search_page(b):
    b.sites = []
    v = b.see("search", query="blue  bikes & co", results=FOUND, pictures=[{"title": "A bike", "url": "http://shop.example/bike", "small": "https://pics.example/1.jpg"}])
    assert v["site"] == "search.dewdrop" and v["title"] == "blue bikes & co"
    assert 'link "Blue <b>bike</b>"' in v["text"] and "<script>alert(1)</script> 100 euro" in v["text"] and "evil" not in v["text"], "what a website wrote is text"
    assert not Site.asked, "the search went nowhere from here"
    assert b.do("control", to="user").json()["query"] == "blue bikes & co"
    b.do("input", events=[{"t": "results", "query": "tea", "results": [], "pictures": []}])                       # what Dewdrop makes of words in the address bar
    assert b.do("control", to="model").json()["query"] == "tea" and "Nothing found" in b.see("read")["text"]


def test_a_given_site_may_be_read_but_not_told_anything(b):
    b.sites = []
    v = b.see("search", query="bikes", results=FOUND, free=["shop.example"])
    assert b.act("click", element=b.number(v, "Other"), free=["shop.example"])["needs"] == {"kind": "site", "site": "other.example"}
    v = b.see("read", free=["shop.example"])
    assert "100 euro" in b.see("click", element=b.number(v, "Blue <b>bike</b>"), free=["shop.example"])["text"], "no question for a page that a search gave"
    v = b.see("open", url="http://shop.example/", free=["shop.example"])
    n = b.number(v, "Zoek een fiets")
    assert b.act("fill", element=n, text="blauw", free=["shop.example"])["needs"] == {"kind": "site", "site": "shop.example", "again": True}
    b.sites = ["shop.example"]
    b.see("fill", element=n, text="blauw")
    b.sites = []
    assert b.act("read")["needs"]["kind"] == "site", "not given in this answer: ask"


def test_a_site_where_the_user_was_is_asked(b):
    b.sites = []
    b.see("open", url="http://shop.example/bike", free=["shop.example"])
    b.do("control", to="user")
    b.do("input", events=[{"t": "go", "url": "http://shop.example/login"}])
    time.sleep(0.6)
    b.do("input", events=[{"t": "text", "text": "cedric"}, {"t": "key", "key": "Enter"}])
    time.sleep(0.6)
    b.do("control", to="model")
    assert b.act("read", free=["shop.example"])["needs"] == {"kind": "site", "site": "shop.example"}, "there is a login now"
    state = b.http.get(f"/v1/{SID}/state").json()
    assert [c["name"] for c in state["cookies"]] == ["login"]
    b.http.delete(f"/v1/{SID}")
    b.start(state)                                                                    # and it is still known in a new browser
    assert b.act("open", url="http://shop.example/", free=["shop.example"])["needs"]["kind"] == "site"


def test_what_a_read_site_leaves_behind_is_not_kept(b):
    b.sites = []
    b.see("open", url="http://shop.example/tracked", free=["shop.example"])
    assert b.http.get(f"/v1/{SID}/state").json()["cookies"] == []
    b.sites = ["shop.example"]
    b.see("read")
    assert [c["name"] for c in b.http.get(f"/v1/{SID}/state").json()["cookies"]] == ["track"]


def test_the_model_gets_a_picture(b):
    assert "picture" not in b.see("open", url="http://shop.example/box")
    v = b.see("open", url="http://shop.example/box", eyes=True)
    im = Image.open(io.BytesIO(base64.b64decode(v["picture"]))).convert("RGB")
    assert im.size == (1100, 760) and im.getpixel((100, 100))[0] > 200 > im.getpixel((100, 100))[1] and im.getpixel((300, 100))[1] > 200
    im = Image.open(io.BytesIO(base64.b64decode(b.see("scroll", eyes=True)["picture"]))).convert("RGB")
    assert im.getpixel((100, 100))[1] > 200, "the part of the page that is on the screen"
    assert "picture" not in b.see("read", eyes=True) and "picture" not in b.see("find", text="x", eyes=True)
    v = b.see("look", eyes=True)
    assert v["picture"] and v["text"] == ""
    b.do("control", to="user")
    assert b.act("look", eyes=True) == {"needs": {"kind": "control"}}


def test_what_the_user_typed_is_dots_in_it(b):
    def ink(v, y):
        im = Image.open(io.BytesIO(base64.b64decode(v["picture"]))).convert("L").crop((4, y + 8, 480, y + 42))
        return hash(im.point(lambda p: 255 if p > 128 else 0).tobytes())
    v = b.see("open", url="http://shop.example/form", eyes=True)
    first = ink(v, 0)
    b.do("control", to="user")
    b.do("input", events=[{"t": "down", "x": 300, "y": 20}, {"t": "up", "x": 300, "y": 20}, {"t": "key", "key": "End"}, {"t": "key", "key": "Backspace"}, {"t": "text", "text": "Q"}])
    b.do("control", to="model")
    v = b.see("look", eyes=True)
    assert ink(v, 0) == first, "minQ looks the same as mine: four dots"
    n = b.number(b.see("read"), "mijn")
    ask = b.act("fill", element=n, text="seen")["needs"]
    b.see("fill", element=n, text="seen", approval=ask["token"])
    assert ink(b.see("look", eyes=True), 0) != first, "what the model typed itself it may see"


def test_sharp_when_it_stands_still(b):
    b.see("open", url="http://shop.example/box")
    r, page = until(b, lambda r, p: r.headers["content-type"] == "image/webp", dots=2)
    assert Image.open(io.BytesIO(r.content)).size == (2200, 1520) and page["url"] == "http://shop.example/box"
    quiet, _ = look(b, int(r.headers["X-Frame"]), wait=1.5, dots=2)
    assert quiet.status_code == 204, "and then it is quiet"
    b.do("control", to="user")
    r, page = look(b, int(r.headers["X-Frame"]), have=page["picture"], dots=2)
    assert r.content == b"" and page["control"] == "user", "the same picture is not sent twice"


def test_a_slow_line_gets_smaller_pictures(b):
    b.see("open", url="http://shop.example/spin")
    r, _ = until(b, lambda r, p: Image.open(io.BytesIO(r.content)).width < 700, light=1)
    assert r.headers["content-type"] == "image/jpeg"


def test_who_looks_sees_where_the_model_clicks(b):
    v = b.see("open", url="http://shop.example/")
    look(b)
    with ThreadPoolExecutor(1) as pool:
        click = pool.submit(b.act, "click", element=b.number(v, "Toon meer"))
        _, page = until(b, lambda r, p: p["cursor"])
        assert "view" in click.result()
    assert page["cursor"]["do"] == "click" and 0 < page["cursor"]["x"] < 1100 and 0 < page["cursor"]["y"] < 760
