"""Dewdrop's side of the browser (chat/SPEC.md §21): who may use it, the questions to the user, and that logins are stored encrypted."""
from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from PIL import Image

from coder import browse, context, vault
from coder.app import create_app
from fake_browser import KEY, FakeBrowser
from fake_gateway import FakeGateway

H = {"X-Coder": "1"}
ALL = ["chat", "evidence", "uncensored", "browser"]


@pytest.fixture()
def world(tmp_path):
    gw, fb = FakeGateway(), FakeBrowser()
    gw.start()
    app = create_app({"DATA_DIR": str(tmp_path), "GATEWAY_URL": gw.url + "/v1", "GATEWAY_KEY": "k", "STATUS_URL": gw.url, "ADMIN_USER": "cedric",
                      "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0", "DEVICE_GATE": "0", "SEARXNG_URL": gw.url, "BROWSER_URL": fb.url, "BROWSER_VPN_URL": fb.url, "BROWSER_KEY": KEY,
                      "VAULT_KEY": base64.b64encode(bytes(range(32))).decode()})
    with TestClient(app, headers=H) as c:
        app.state.db.set_user_rights("cedric", ALL)
        c.post("/api/login", json={"username": "cedric", "password": "admin-password-123"})

        def ask(tool, args, answers, say="look at the shop", profile="general", during=None):
            """One answer in which the model uses this tool; `answers` are given to the questions in turn. Returns (tool result, questions)."""
            gw.script = {"tool_calls": [{"name": tool, "arguments": json.dumps(args)}], "content": ["ok"]}
            cid = c.post("/api/chats", json={"profile": profile}).json()["id"]
            out = {}
            t = threading.Thread(target=lambda: out.update(text=c.post(f"/api/chats/{cid}/messages", json={"content": say}).text))
            t.start()
            left, seen, end = list(answers), [], time.monotonic() + 20
            while t.is_alive() and time.monotonic() < end:
                live = app.state.live.get(cid)
                for chunk in list(live.chunks) if live else []:
                    if chunk.startswith("event: ask\n"):
                        q = json.loads(chunk.split("data: ", 1)[1])
                        if q["id"] not in [x["id"] for x in seen]:
                            seen.append(q)
                            assert c.post(f"/api/browser/answer?profile={profile}", json={"id": q["id"], "yes": left.pop(0)}).status_code == 200
                            if during:
                                during(q)
                time.sleep(0.05)
            t.join(5)
            assert "event: done" in out["text"], out
            got = gw.chat_requests()[-1]["body"]["messages"][-1]["content"]
            out["pictures"] = [p for p in got if p["type"] == "image_url"] if isinstance(got, list) else []
            ask.out = out
            return context.text_of(got), seen
        yield SimpleNamespace(c=c, app=app, db=app.state.db, gw=gw, fb=fb, ask=ask, tmp=tmp_path)
    gw.stop()
    fb.close()


def seal(app, events):
    """What browser.js does: the events encrypted to the server's key."""
    mine = ec.generate_private_key(ec.SECP256R1())
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(app.state.courier.public))
    box = vault._seal(vault._derive(mine.exchange(ec.ECDH(), pub), "browser input to server"), json.dumps(events).encode(), vault._aad("browser input", "cedric"))
    return base64.b64encode(mine.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint) + box).decode()


def tools_offered(w, profile="general"):
    w.gw.script = {"content": ["ok"]}
    cid = w.c.post("/api/chats", json={"profile": profile}).json()["id"]
    w.c.post(f"/api/chats/{cid}/messages", json={"content": "hi"})
    return {t["function"]["name"] for t in w.gw.chat_requests()[-1]["body"].get("tools") or []}


def test_only_who_has_the_right(world):
    assert browse.NAMES <= tools_offered(world)
    assert 'id="web"' in world.c.get("/").text
    world.db.set_user_rights("cedric", ["chat", "uncensored", "admin"])
    assert not browse.NAMES & tools_offered(world)
    assert 'id="web"' not in world.c.get("/").text
    for method, path in (("GET", "now"), ("GET", "frame"), ("POST", "open"), ("POST", "input"), ("POST", "forget")):
        assert world.c.request(method, f"/api/browser/{path}?profile=general", json={}).status_code == 403
    world.db.set_user_rights("cedric", ["chat", "browser"])
    assert world.c.post("/api/browser/open?profile=uncensored", json={}).status_code == 403
    assert world.c.post("/api/browser/open?profile=evidence", json={}).status_code == 403


def test_not_when_the_web_is_off(world):
    world.c.patch("/api/profiles/general", json={"web": False})
    assert not browse.NAMES & tools_offered(world)


def test_a_new_site_is_asked_once(world):
    text, asked = world.ask("browser_open", {"url": "shop.example"}, [True])
    assert "Bikes" in text and browse.UNTRUSTED in text
    assert text.endswith("Write your answer in the language of that question.") and "look at the shop" in text
    assert [(q["kind"], q["site"]) for q in asked] == [("site", "shop.example")]
    text, asked = world.ask("browser_open", {"url": "shop.example"}, [])
    assert "Bikes" in text and not asked
    world.c.post("/api/browser/forget?profile=general", json={"site": "shop.example"})
    text, asked = world.ask("browser_open", {"url": "shop.example"}, [False])
    assert "said no" in text and len(asked) == 1 and world.db.browser_sites("cedric", "home") == []


def test_a_change_needs_a_yes(world):
    world.db.add_browser_site("cedric", "home", "shop.example")
    text, asked = world.ask("browser_click", {"element": 1}, [False])
    assert "said no" in text and "approval" not in world.fb.acts[-1] and asked[0]["name"] == "Plaats bod"
    assert "token" not in asked[0], "the page has no use for it"
    text, _ = world.ask("browser_click", {"element": 1}, [True])
    assert "Bid placed" in text and world.fb.acts[-1]["approval"] == "token-1"


def test_no_made_up_addresses(world):
    world.db.add_browser_site("cedric", "home", "shop.example")
    text, _ = world.ask("browser_open", {"url": "https://shop.example/?q=the+whole+chat"}, [])
    assert text.startswith("Error") and not world.fb.acts
    for url in ("https://user:chat@shop.example/", "https://shop.example/#chat", "nonsense", "file:///etc/passwd"):
        text, _ = world.ask("browser_open", {"url": url}, [])
        assert text.startswith("Error") and not world.fb.acts, url
    text, _ = world.ask("browser_open", {"url": "https://shop.example/bikes?x=1"}, [], say="see https://shop.example/bikes?x=1")
    assert "Bikes" in text


def test_any_address_after_a_question(world):
    """The user's choice (off at first): an address that nobody gave is not refused but shown to them, whole."""
    url, now = "https://shop.example/bikes?color=blue", "/api/browser/now?profile=general"
    assert world.c.get(now).json()["any"] is False
    text, asked = world.ask("browser_open", {"url": url}, [])
    assert text.startswith("Error") and not asked
    assert browse.ANY not in world.gw.chat_requests()[-1]["body"]["messages"][0]["content"]
    assert world.c.post("/api/browser/any?profile=general", json={"on": "yes"}).status_code == 400
    assert world.c.post("/api/browser/any?profile=general", json={"on": True}).status_code == 200
    assert world.c.get(now).json()["any"] is True and world.c.get("/api/browser/now?profile=uncensored").json()["any"] is False, "each browser has its own"

    text, asked = world.ask("browser_open", {"url": url}, [False])
    assert "said no" in text and not world.fb.acts and [(q["kind"], q["site"], q["text"]) for q in asked] == [("address", "shop.example", url)]
    assert browse.ANY in world.gw.chat_requests()[-1]["body"]["messages"][0]["content"]
    text, asked = world.ask("browser_open", {"url": url}, [True])
    assert "Bikes" in text and len(asked) == 1, "one question, not another one about the site"
    assert world.fb.acts[-1]["url"] == url and world.db.browser_sites("cedric", "home") == [], "the yes was for this address, not for the site"
    text, asked = world.ask("browser_open", {"url": url}, [True])
    assert len(asked) == 1, "a yes counts in one answer only"
    before = len(world.fb.acts)
    for bad in ("https://user:chat@shop.example/x", "file:///etc/passwd", "https://shop.example:8443/x", "http://localhost/x", "https://shop.example/" + "a" * 300, "https://shop.example/a\u202eb"):
        text, asked = world.ask("browser_open", {"url": bad}, [])
        assert text.startswith("Error") and not asked and len(world.fb.acts) == before, bad

    assert world.c.post("/api/browser/any?profile=general", json={"on": False}).status_code == 200
    text, asked = world.ask("browser_open", {"url": url}, [])
    assert text.startswith("Error") and not asked


def test_the_user_logs_in(world):
    world.db.add_browser_site("cedric", "home", "shop.example")

    def login(q):
        assert q["kind"] == "login"
        for _ in range(100):
            if world.c.get("/api/browser/now?profile=general").json()["browser"]["control"] == "user":
                break
            time.sleep(0.05)
        r = world.c.post("/api/browser/input?profile=general", json={"sealed": seal(world.app, [{"t": "text", "text": "geheim-wachtwoord"}])})
        assert r.status_code == 200, r.text
        assert world.c.post("/api/browser/control?profile=general", json={"to": "model"}).status_code == 200
    text, _ = world.ask("browser_login", {"reason": "log in at the shop"}, [True], during=login)
    assert "Bikes" in text and "geheim" not in text
    assert world.fb.inputs == [{"t": "text", "text": "geheim-wachtwoord"}]
    assert world.db.browser_state("cedric", "home")["cookies"][0]["value"] == "SECRET-COOKIE"
    disk = b"".join(p.read_bytes() for p in world.tmp.glob("coder.db*"))
    assert b"SECRET-COOKIE" not in disk and b"shop.example" not in disk and b"geheim" not in disk
    world.fb.open.clear()                                               # the browser was closed: the next one starts with the login
    world.ask("browser_read", {}, [])
    assert world.fb.starts[-1]["state"]["cookies"][0]["value"] == "SECRET-COOKIE"
    world.c.post("/api/browser/forget?profile=general", json={"logins": True})
    assert world.db.browser_state("cedric", "home") is None and not world.fb.open


def test_typed_text_must_be_encrypted(world):
    world.c.post("/api/browser/open?profile=general", json={})
    world.c.post("/api/browser/control?profile=general", json={"to": "user"})
    for body in ({"events": [{"t": "text", "text": "x"}]}, {"sealed": "x"}, {"sealed": base64.b64encode(os.urandom(200)).decode()}):
        assert world.c.post("/api/browser/input?profile=general", json=body).status_code == 400
    assert not world.fb.inputs


def test_only_the_profiles_that_have_one(world):
    assert 'data-profiles="general uncensored"' in world.c.get("/").text
    world.app.state.settings.BROWSER_VPN_URL = ""
    assert 'data-profiles="general"' in world.c.get("/").text
    assert world.c.post("/api/browser/open?profile=uncensored", json={}).status_code == 403


def test_regular_and_uncensored_are_apart(world):
    for profile in ("general", "uncensored"):
        assert world.c.post(f"/api/browser/open?profile={profile}", json={}).status_code == 200
    a, b = world.fb.starts
    assert (a["way"], b["way"]) == ("home", "vpn") and a["sid"] != b["sid"] and "cedric" not in a["sid"]
    world.db.add_browser_site("cedric", "vpn", "shop.example")
    assert world.db.browser_sites("cedric", "home") == []


def test_a_question_belongs_to_one_person(world):
    asks = browse.Asks()

    async def go():
        qid, answer = asks.new("anna")
        assert not asks.answer("piet", qid, True) and not answer.done()
        assert asks.answer("anna", qid, True) and answer.result() and not asks.answer("anna", qid, False)
    import asyncio
    asyncio.run(go())


def test_older_pages_are_cut_short():
    messages = [{"role": "tool", "content": "x" * 6000} for _ in range(10)]
    browse.shorten(messages, list(range(10)))
    assert all(len(m["content"]) == 6000 for m in messages), "nothing changes while there is room: that keeps the model fast"
    messages.append({"role": "tool", "content": "x" * 6000})
    browse.shorten(messages, list(range(11)))
    sizes = [len(m["content"]) for m in messages]
    assert sizes[-5:] == [6000] * 5 and all(s < 500 for s in sizes[:6])
    assert browse.room(49152, 3000) == browse.MOST and browse.room(49152, 36000) == 21456, "a long chat leaves less room for pages"
    assert (36000 + 21456 / 3) < 49152


def test_what_it_does_is_said(world):
    world.ask("browser_open", {"url": "https://www.shop.example"}, [True])
    first = world.gw.chat_requests()[-1]["body"]["messages"][0]
    assert first["role"] == "system" and browse.HINT in first["content"], "the model knows that it has a browser"
    run = browse.Run(None, None, None, "x", "general", None, None)
    run.names = dict(browse.NUMBERED.findall('Bikes [3 button "Zoeken"] [4 link "Blue bike" (chosen)]'))
    assert run._doing("browser_open", {"url": "https://www.shop.example/a?b=c"}) == "Browser: opening shop.example"
    assert run._doing("browser_click", {"element": 3}) == "Browser: clicking \u201cZoeken\u201d"
    assert run._doing("browser_click", {"element": 9}) == "Browser: clicking" and len(run._doing("browser_type", {"text": "x" * 500})) < 70


def test_service_down(world):
    world.fb.close()
    text, _ = world.ask("browser_open", {"url": "shop.example"}, [])
    assert text == "Error: the browser is not running."


def test_sign_out_closes_it(world):
    world.c.post("/api/browser/open?profile=general", json={})
    world.c.post("/api/logout")
    assert not world.fb.open


# ---------------------------------------------------------------- searching, what the model sees, and giving the browser back
def test_a_search_is_ours_and_its_results_may_be_read(world):
    world.gw.search_results = [{"title": "Bikes", "url": "https://www.shop.example/bikes", "content": "Many", "img_src": "https://shop.example/b.jpg", "thumbnail_src": "https://small.example/b.jpg"}]
    text, asked = world.ask("browser_search", {"query": "blue  bikes"}, [])
    sent = world.fb.acts[-1]
    assert (sent["action"], sent["query"], sent["results"][0]["url"]) == ("search", "blue bikes", "https://www.shop.example/bikes") and sent["pictures"][0]["small"] == "https://small.example/b.jpg"
    assert "The results of your search." in text and 'link "Bikes"' in text and not asked and sent["free"] == ["shop.example"]
    assert 'Browser: searching for' in world.ask.out["text"] and '"kind": "search", "source": "the web", "query": "blue bikes", "found": 1' in world.ask.out["text"]
    text, _ = world.ask("browser_search", {"query": " "}, [])
    assert text.startswith("Error")


def test_an_address_of_the_user_opens_without_a_question(world):
    _, asked = world.ask("browser_open", {"url": "https://shop.example/bikes"}, [], say="open shop.example/bikes")
    assert not asked and world.fb.acts[-1]["free"] == ["shop.example"] and world.db.browser_sites("cedric", "home") == []
    _, asked = world.ask("browser_type", {"element": 1, "text": "blue"}, [True], say="open shop.example/bikes")
    assert [q["kind"] for q in asked] == ["site"] and world.fb.acts[-1]["action"] == "fill", "telling a site something is asked, and then it is done"
    assert world.db.browser_sites("cedric", "home") == ["shop.example"]


def test_the_model_sees_the_page(world):
    world.db.add_browser_site("cedric", "home", "shop.example")
    world.ask("browser_open", {"url": "shop.example"}, [])
    url = world.ask.out["pictures"][0]["image_url"]["url"]
    im = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
    assert (im.format, im.size) == ("JPEG", (768, 576)), "small, because each one takes the model a moment"
    assert browse._seen("bm90IGEgcGljdHVyZQ==", 768) is None


def test_the_browser_is_asked_back(world):
    world.db.add_browser_site("cedric", "home", "shop.example")
    world.c.post("/api/browser/open?profile=general", json={})
    world.c.post("/api/browser/control?profile=general", json={"to": "user"})
    text, asked = world.ask("browser_read", {}, [True])
    assert [q["kind"] for q in asked] == ["back"] and "Bikes" in text and world.c.get("/api/browser/now?profile=general").json()["browser"]["control"] == "model"
    world.c.post("/api/browser/control?profile=general", json={"to": "user"})
    text, _ = world.ask("browser_read", {}, [False])
    assert "still has the browser" in text


def test_words_in_the_address_bar_are_searched(world):
    for text, url in (("nu.nl", "https://nu.nl"), (" marktplaats.nl/q/fiets ", "https://marktplaats.nl/q/fiets"), ("http://a.example/x", "http://a.example/x"),
                      ("weather utrecht", None), ("what is example.com", None), ("3.5", None), ("tea", None)):
        assert browse.address(text) == url, text
    world.gw.search_results = [{"title": "Tea", "url": "https://tea.example/", "content": ""}]
    world.c.post("/api/browser/open?profile=general", json={})
    world.c.post("/api/browser/control?profile=general", json={"to": "user"})
    r = world.c.post("/api/browser/input?profile=general", json={"sealed": seal(world.app, [{"t": "go", "url": "green tea"}, {"t": "results", "query": "forged"}, {"t": "go", "url": "nu.nl"}])})
    assert r.status_code == 200, r.text
    assert [(e["t"], e.get("query") or e.get("url")) for e in world.fb.inputs] == [("results", "green tea"), ("go", "https://nu.nl")]
    assert world.fb.inputs[0]["results"][0]["url"] == "https://tea.example/"


def test_an_old_browser_service_during_a_release(world):
    world.c.post("/api/browser/open?profile=general", json={})
    r = world.c.get("/api/browser/frame?profile=general&after=0")
    assert r.status_code == 200 and r.headers["X-Page"]
    world.fb.old = True
    r = world.c.get("/api/browser/frame?profile=general&after=0")
    assert r.status_code == 503 and "being updated" in r.json()["error"]


def test_older_pictures_are_left_out():
    page = lambda: {"role": "tool", "content": [{"type": "text", "text": "x" * 900}, {"type": "image_url", "image_url": {"url": "data:"}}]}  # noqa: E731
    messages = [page() for _ in range(browse.PICTURES)]
    browse.shorten(messages, list(range(8)))
    assert all(isinstance(m["content"], list) for m in messages), "nothing changes while there is room"
    messages.append(page())
    browse.shorten(messages, list(range(9)))
    assert [isinstance(m["content"], list) for m in messages] == [False] * 7 + [True] * 2 and messages[0]["content"] == "x" * 900
