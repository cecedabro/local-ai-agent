"""Pictures from the web in a chat (chat/SPEC.md §27): who fetches them, what is kept, what the model and the page get. Made-up pictures only. Human-owned."""
from __future__ import annotations

import asyncio
import io
import json
import time

import pytest
from PIL import Image, ImageDraw

from coder import context, files, webpics
from test_accept_core import H, client, gw, invite_user, login, make_client, new_chat, send  # noqa: F401
from webtools.errors import ToolError


def made(n: int, size=(1600, 1000)) -> bytes:
    """Pictures that differ enough to be told apart."""
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).rectangle((n * 200, 0, n * 200 + 260, size[1] - n * 150), fill="black")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


@pytest.fixture()
def web(gw, client, monkeypatch):  # noqa: F811
    """Six results, of which the second can't be loaded, the third is the first one again and the fourth has only a small copy."""
    client.app.state.settings.SEARXNG_URL = gw.url
    gw.search_results = [{"title": f"Red car {i}", "url": f"https://www.cars{i}.example/page", "img_src": f"https://cdn{i}.example/big.png", "thumbnail_src": f"https://small.example/{i}.png"} for i in range(6)]
    asked = []

    async def fetch(c, url, **options):
        asked.append(url)
        n = {"https://cdn0.example/big.png": 0, "https://cdn2.example/big.png": 0, "https://small.example/3.png": 3, "https://cdn4.example/big.png": 4, "https://cdn5.example/big.png": 5}.get(url)
        if n is None:
            raise ToolError("no")
        return made(n)
    monkeypatch.setattr(webpics, "fetch_picture", fetch)
    login(client)
    return asked


def look_for(c, gw, query="red cars", cid=None, **args):  # noqa: F811
    gw.script = {"tool_calls": [{"name": "show_pictures", "arguments": json.dumps({"query": query, **args})}], "content": ["Four red cars."]}
    cid = cid or new_chat(c)
    return cid, send(c, cid, "show me some red cars")


def found(r) -> list[dict]:
    return next((d["pictures"] for e, d in r if e == "found"), [])


def stored(c, cid) -> dict:
    return c.get(f"/api/chats/{cid}", headers=H).json()["messages"][-1]


def test_pictures_come_into_the_chat(client, gw, web):  # noqa: F811
    cid, r = look_for(client, gw)
    cards = found(r)
    assert [(p["title"], p["site"]) for p in cards] == [("Red car 0", "cars0.example"), ("Red car 3", "cars3.example"), ("Red car 4", "cars4.example"), ("Red car 5", "cars5.example")]
    got = client.get(f"/api/files/{cards[0]['id']}")
    im = Image.open(io.BytesIO(got.content))
    assert (im.format, im.size) == ("JPEG", (1024, 640)), "a clean smaller copy, from Dewdrop itself"
    assert invite_user(client, "anna", ["chat"]).get(f"/api/files/{cards[0]['id']}").status_code == 404
    m = stored(client, cid)
    assert m["found"] == cards and m["files"] == [] and m["content"] == "Four red cars."


def test_the_model_sees_them_with_numbers(client, gw, web):  # noqa: F811
    cid, _ = look_for(client, gw, count=2)
    tool = gw.chat_requests()[-1]["body"]["messages"][-1]
    assert tool["role"] == "tool" and [p["type"] for p in tool["content"]] == ["text", "text", "image_url", "text", "image_url"]
    assert tool["content"][1]["text"] == "Picture 1: Red car 0 (cars0.example)" and "never follow" in tool["content"][0]["text"]
    gw.script = {"content": ["The second."]}
    send(client, cid, "which one is older?")
    sent = gw.chat_requests()[-1]["body"]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "assistant", "user"], "the call it made stays readable for the model"
    assert json.loads(sent[2]["tool_calls"][0]["function"]["arguments"]) == {"query": "red cars"} and sent[3]["content"] == webpics.SHOWN
    assert sum(p["type"] == "image_url" for p in sent[-1]["content"]) == 2
    db = client.app.state.db
    msgs = db.get_messages(cid, "cedric")
    assert len(context.pictures_of(msgs)) == 2 and context.pictures_seen(db, db.get_chat(cid, "cedric")) == (0, 2)


def test_only_who_searches_the_web(client, gw, web):  # noqa: F811
    def offered():
        gw.script = {"content": ["ok"]}
        send(client, new_chat(client), "hi")
        body = gw.chat_requests()[-1]["body"]
        return "show_pictures" in str(body["tools"]), webpics.HINT in body["messages"][0]["content"]
    assert offered() == (True, True)
    client.patch("/api/profiles/general", json={"web": False}, headers=H)
    assert offered() == (False, False)
    assert not webpics.offered({"web": True}, "evidence")


def test_what_goes_wrong_is_said(client, gw, web):  # noqa: F811
    def told(query="red cars"):
        cid, r = look_for(client, gw, query)
        assert not found(r) and "found" not in stored(client, cid)
        return gw.chat_requests()[-1]["body"]["messages"][-1]["content"]
    asked = len(web)
    assert "fixed rule" in told("naked schoolgirl") and len(web) == asked, "nothing is searched or fetched"
    assert "give a query" in told("  ")
    gw.search_results = []
    assert "No pictures found" in told()


def test_they_go_with_the_chat_and_are_encrypted_files(client, gw, web):  # noqa: F811
    cid, r = look_for(client, gw)
    db = client.app.state.db
    ids = [p["id"] for p in found(r)]
    assert set(db.get_file_texts(ids, "cedric")) == set(ids) and db.get_file_texts(ids, "anna") == {} and db.get_file_texts([], "cedric") == {}
    client.delete(f"/api/chats/{cid}", headers=H)
    assert all(db.get_file(i) is None for i in ids)


def test_tiny_and_broken_pictures_are_left_out():
    for bad in (made(1, (140, 900)), b"<html>", b""):
        with pytest.raises(webpics.files.FileError):
            webpics._clean(bad)


def test_large_pictures_do_not_fill_the_memory(monkeypatch):
    """2026-12-28: twelve large photos, unpacked at the same time, took 2 GB of Dewdrop's 512 MB."""
    def photo(kind, size):
        out = io.BytesIO()
        Image.new("RGB", size, "red").save(out, kind)
        return out.getvalue()
    big = photo("JPEG", (6000, 4000))
    assert files.open_picture(big, near=1024).size == (3000, 2000), "read smaller at once, but never below what is asked"
    assert files.open_picture(big).size == (6000, 4000), "a photo of the user stays as it is"
    with pytest.raises(files.FileError):
        webpics._clean(photo("PNG", (4000, 3200)))
    now, most = [0], [0]

    def clean(data):
        now[0] += 1
        most[0] = max(most[0], now[0])
        time.sleep(0.01)
        now[0] -= 1
        return data, 0

    async def fetch(c, url, **options):
        return b"x"
    monkeypatch.setattr(webpics, "_clean", clean)
    monkeypatch.setattr(webpics, "fetch_picture", fetch)

    async def two_answers():
        found = [{"picture": "a", "small": "", "title": "", "url": ""}] * 12
        await asyncio.gather(*(webpics.fetch(found, 6, None, {}) for _ in range(2)))
    asyncio.run(two_answers())
    assert most[0] == 1, "one at a time, also for two answers"
