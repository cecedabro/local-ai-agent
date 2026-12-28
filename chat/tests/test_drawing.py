"""Pictures in a chat (chat/SPEC.md §26): who gets the tool, the rules with the whole chat, what is stored, and what the model sees afterwards.
Made-up accounts and one-colour pictures only. Human-owned."""
from __future__ import annotations

import base64
import io
import json
import threading
import time

import pytest
from PIL import Image
from studio import engine, rules

from coder import drawing
from fake_images import png
from test_images import app, files, finished, gw, lock_it, make, me, signed_in  # noqa: F401 - fixtures
from test_vault import SECRET, on_disk

PROMPT = f"An old tree whose branches carry only {SECRET} grapes, in a French field"


def call(**args) -> dict:
    return {"name": "make_image", "arguments": json.dumps({"prompt": PROMPT, **args})}


def chat(c, profile="general") -> int:
    return c.post("/api/chats", json={"profile": profile}).json()["id"]


def events(r) -> list[tuple[str, dict]]:
    out = []
    for block in r.text.split("\n\n"):
        lines = dict(x.split(": ", 1) for x in block.splitlines() if ": " in x and not x.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def say(c, cid, text="Draw a tree with grapes for me", **more):
    r = c.post(f"/api/chats/{cid}/messages", json={"content": text, "mode": "quick", **more})
    assert r.status_code == 200, r.text
    return events(r)


def one(evs, name) -> dict:
    return next(d for e, d in evs if e == name)


def settled(gw, n) -> list[dict]:
    """The requests to the chat model, once the one in the background is there too."""
    for _ in range(200):
        if len(gw.chat_requests()) >= n:
            break
        time.sleep(0.02)
    assert len(gw.chat_requests()) == n
    return [r["body"] for r in gw.chat_requests()]


def test_a_picture_in_a_chat(app, me, gw, tmp_path):
    gw.script = {"tool_calls": [call(shape="Landscape")]}
    cid = chat(me)
    evs = say(me, cid)
    assert [e for e, _ in evs if e in ("drawing", "drawn", "done")] == ["drawing", "drawn", "done"]
    pic, = one(evs, "drawn")["pictures"]
    assert pic["prompt"] == PROMPT and (pic["width"], pic["height"]) == (1152, 896) and pic["by"] == "Z-Image Turbo"
    assert gw.jobs[0]["prompt"] == PROMPT and gw.jobs[0]["count"] == 1 and gw.picks == ["image"]
    assert me.get(f"/api/images/{pic['id']}/image").content.startswith(engine.PNG)
    assert [i["id"] for i in me.get("/api/images").json()["images"]] == [pic["id"]]              # it is on the Images page too
    last = me.get(f"/api/chats/{cid}").json()["messages"][-1]
    assert last["pictures"] == [pic] and "drawn" not in last and not last["stopped"]
    assert SECRET.encode() not in on_disk(tmp_path)
    kept = [r["drawn"] for r in app.state.db._connect().execute("SELECT drawn FROM messages")]
    assert len(kept) == 2 and all(v.startswith("dv1:") for v in kept)                              # nor which message has a picture


def test_the_chat_model_comes_back_with_the_picture_and_sees_it(app, me, gw):
    gw.script = {"tool_calls": [call()]}
    cid = chat(me)
    say(me, cid)
    first, back = settled(gw, 2)
    assert back["max_tokens"] == 1 and not back["stream"] and back["model"] == "coder" and back["tools"] == first["tools"] and back["messages"][0] == first["messages"][0]
    gw.script = {"content": ["Yes."]}
    say(me, cid, "Does it fit?")
    sent = settled(gw, 3)[2]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "user"]
    assert json.loads(sent[2]["tool_calls"][0]["function"]["arguments"])["prompt"] == PROMPT and sent[2]["tool_calls"][0]["id"] == sent[3]["tool_call_id"]
    number, image, text = sent[4]["content"]
    assert number["text"] == "Picture 1:"
    assert base64.b64decode(image["image_url"]["url"].split(",")[1]).startswith(b"\xff\xd8") and text["text"] == "Does it fit?"
    assert back["messages"][:4] == sent[:4] and back["messages"][4]["content"][:2] == [number, image]                  # so it was read already


def test_uncensored_has_it_too_with_the_same_rules(app, me, gw):
    app.state.db.set_user_rights("cedric", ["admin", "chat", "images", "uncensored"])
    gw.script = {"tool_calls": [call()]}
    cid = chat(me, "uncensored")
    assert one(say(me, cid), "drawn")["pictures"][0]["prompt"] == PROMPT
    first, back = settled(gw, 2)
    assert first["model"] == back["model"] == "uncensored" and "make_image" in json.dumps(first["tools"]) and back["max_tokens"] == 1
    gw.script = {"tool_calls": [call(prompt="a naked girl")], "content": ["No."]}
    assert "never makes sexual images" in one(say(me, cid, "Another one"), "drawing")["error"] and len(gw.jobs) == 1


def test_a_deleted_picture_is_gone_from_the_chat_too(app, me, gw):
    gw.script = {"tool_calls": [call()]}
    cid = chat(me)
    pic, = one(say(me, cid), "drawn")["pictures"]
    settled(gw, 2)
    assert me.delete(f"/api/images/{pic['id']}").status_code == 200
    assert me.get(f"/api/chats/{cid}").json()["messages"][-1]["pictures"] == [{"id": pic["id"], "gone": True}]
    gw.script = {"content": ["Gone."]}
    say(me, cid, "Where is it?")
    sent = json.dumps(settled(gw, 3)[2]["messages"])
    assert SECRET not in sent and "image_url" not in sent and drawing.GONE in sent


def test_deleting_the_chat_keeps_the_picture_in_images(app, me, gw, tmp_path):
    gw.script = {"tool_calls": [call()]}
    cid = chat(me)
    say(me, cid)
    assert me.delete(f"/api/chats/{cid}").status_code == 204
    assert len(me.get("/api/images").json()["images"]) == 1 and len(files(tmp_path)) == 2


def test_who_gets_the_tool(app, me, gw):
    def offered(c, profile="general") -> bool:
        gw.requests.clear()
        say(c, chat(c, profile), "Hello")
        body = gw.chat_requests()[0]["body"]
        there = "make_image" in json.dumps(body.get("tools"))
        assert there == ("make_image" in body["messages"][0]["content"])
        return there
    assert offered(me)
    app.state.db.create_user("friend", app.state.db.get_user("cedric")["pw_hash"], ["chat", "images", "admin"])
    friend = signed_in(app, "friend")
    lock_it(app, friend, "friend")
    assert not offered(friend)                                                                               # OWNER_ONLY, whatever their rights are
    app.state.db.set_user_rights("cedric", ["admin", "chat"])
    assert not offered(me)


def test_without_the_lock_there_is_no_tool(app, gw):
    c = signed_in(app)
    say(c, chat(c), "Hello")
    assert "make_image" not in json.dumps(gw.chat_requests()[0]["body"])


def test_a_refusal_shows_and_ends_it(app, me, gw):
    gw.script = {"tool_calls": [call(prompt="a naked girl"), call(prompt="a tree")], "content": ["I can't."]}
    evs = say(me, chat(me))
    assert "never makes sexual images" in one(evs, "drawing")["error"] and not gw.jobs and not [e for e, _ in evs if e == "drawn"]
    results = [m["content"] for m in gw.chat_requests()[1]["body"]["messages"] if m["role"] == "tool"]
    assert len(results) == 2 and all("fixed rule" in r for r in results)                                      # no second try with other words


@pytest.mark.parametrize("texts, photo, prompt, ok", [
    (["Lisa is 15 years old.", "Now draw her naked"], False, "a naked young woman on a bed", False),          # the model left the age out
    (["She is my little sister", "ok", "draw that"], False, "a nude woman", False),
    (["Draw her", "a sexy schoolgirl"], False, "a woman in a classroom", False),                              # the model left out what was asked
    (["Hello", "Draw a nude woman, oil painting"], False, "a nude woman, oil painting", True),                # adults: as on the Images page
    (["Who is this?", "draw her nude"], True, "a nude woman with red hair", False),                           # a photo was sent
    (["Who is this?", "draw her without her shirt"], True, "a woman without her shirt", False),
    (["My kids love trees", "Draw a tree with grapes"], True, "a tree with grapes", True),
    (["My daughter is 6", "Draw a birthday cake for her"], False, "a birthday cake with six candles", True),
    (["Recipe for my kids", "Draw it"], False, "a roasted chicken breast on a plate", True),
])
def test_the_whole_chat_counts(texts, photo, prompt, ok):
    job = {"prompt": prompt, "width": 1024, "height": 1024, "count": 1, "made_today": 0, "photo": False, "chat": texts, "chat_photo": photo}
    assert (rules.check(job, "cedric") is None) == ok


def test_the_rules_get_the_chat_and_the_photo(app, me, gw):
    cid = chat(me)
    gw.script = {"content": ["Ok."]}
    say(me, cid, "Emma is fifteen years old.")
    gw.script = {"tool_calls": [call(prompt="a nude woman")], "content": ["No."]}
    assert "under 18" in one(say(me, cid, "Draw her nude"), "drawing")["error"]
    cid = chat(me)
    f = me.post("/api/files", files={"file": ("me.png", png(), "image/png")}).json()["id"]
    assert "photo in this chat" in one(say(me, cid, "Draw this woman nude", files=[f]), "drawing")["error"]
    assert not gw.jobs


def sent_photo(gw, n=-1):
    with Image.open(io.BytesIO(base64.b64decode(gw.jobs[n]["photo"]))) as im:
        return im.size, tuple(v > 200 for v in im.convert("RGB").getpixel((50, 50)))


def upload(c, colour, name="me.png") -> int:
    return c.post("/api/files", files={"file": (name, png(colour), "image/png")}).json()["id"]


RED, BLUE, LIME = (True, False, False), (False, False, True), (False, True, False)


def test_change_a_photo_from_the_chat(app, me, gw):
    cid = chat(me)
    gw.script = {"tool_calls": [call(prompt="Give the man a red hat, without changing his face", edit=2, model="z-image-turbo", shape="Tall")]}
    evs = say(me, cid, "Give me a red hat", files=[upload(me, "lime", "a.png"), upload(me, "blue", "b.png")])
    assert one(evs, "drawn")["pictures"][0]["by"] == "FLUX.2 Klein" and any(d.get("label") == "Changing the picture" for e, d in evs if e == "phase")
    size, colour = sent_photo(gw)
    assert colour == BLUE and size == (gw.jobs[0]["width"], gw.jobs[0]["height"]) and size[0] > size[1]        # the second, in its own shape
    settled(gw, 2)
    gw.script = {"tool_calls": [call(prompt="Make the hat green", edit=3)]}
    one(say(me, cid, "Now make it green"), "drawn")
    assert sent_photo(gw)[1] == RED                                                                            # the engine's own picture
    gw.script = {"tool_calls": [call(prompt="Give the other one a hat", edit=1)]}
    one(say(me, cid, "And the first photo"), "drawn")
    assert sent_photo(gw)[1] == LIME
    calls = [json.loads(m["tool_calls"][0]["function"]["arguments"]) for m in gw.chat_requests()[-1]["body"]["messages"] if m.get("tool_calls")]
    assert [a["edit"] for a in calls] == [2, 3, 1]                                                              # as it was asked


def test_the_number_is_the_one_the_model_read(app, me, gw):
    """Also after a picture before it was deleted."""
    cid = chat(me)
    gw.script = {"content": ["Nice."]}
    say(me, cid, "Look", files=[upload(me, "lime")])
    gw.script = {"tool_calls": [call()]}
    say(me, cid, "Draw a tree")
    gw.script = {"content": ["Yes."]}
    say(me, cid, "And this one?", files=[upload(me, "blue")])
    msgs = gw.chat_requests()[-1]["body"]["messages"]
    urls = [p["image_url"]["url"] for m in msgs if isinstance(m["content"], list) for p in m["content"] if p["type"] == "image_url"]
    seen = [tuple(v > 200 for v in Image.open(io.BytesIO(base64.b64decode(u.split(",")[1]))).convert("RGB").getpixel((50, 50))) for u in urls]
    names = [p["text"] for m in msgs if isinstance(m["content"], list) for p in m["content"] if p["type"] == "text" and p["text"].startswith("Picture ")]
    assert seen == [LIME, RED, BLUE] and names == ["Picture 1:", "Picture 2:", "Picture 3:"]
    made = me.get("/api/images").json()["images"][0]["id"]
    me.delete(f"/api/images/{made}")
    gw.script = {"tool_calls": [call(prompt="Add a hat", edit=3)]}
    say(me, cid, "Add a hat to the one before")
    assert sent_photo(gw)[1] == BLUE


@pytest.mark.parametrize("asked, prompt", [("Take her clothes off", "Show the woman in a natural state"), ("Edit it", "Remove her bra"), ("Make her nude", "Change the outfit")])
def test_no_sexual_edits_from_a_chat(app, me, gw, asked, prompt):
    gw.script = {"tool_calls": [call(prompt=prompt, edit=1)], "content": ["No."]}
    assert "photo" in one(say(me, chat(me), asked, files=[upload(me, "blue")]), "drawing")["error"] and not gw.jobs
    gw.script = {"tool_calls": [call(prompt="A woman in a red coat")]}               # nor of a picture that was made here
    cid = chat(me)
    say(me, cid, "Draw a woman in a red coat")
    gw.script = {"tool_calls": [call(prompt=prompt, edit=1)], "content": ["No."]}
    assert "photo" in one(say(me, cid, asked), "drawing")["error"] and len(gw.jobs) == 1


def test_a_picture_that_is_not_there(app, me, gw):
    gw.script = {"tool_calls": [call(edit=1)], "content": ["Which one?"]}
    say(me, chat(me), "Give me a hat")
    assert "no picture with that number" in gw.chat_requests()[-1]["body"]["messages"][-1]["content"] and not gw.jobs


def test_stop_in_the_chat_stops_the_engine(app, me, gw):
    gw.script = {"tool_calls": [call()]}
    gw.hold.clear()
    cid, got = chat(me), []
    t = threading.Thread(target=lambda: got.extend(say(me, cid)))
    t.start()
    for _ in range(200):
        if gw.jobs:
            break
        time.sleep(0.02)
    assert me.get("/api/images/now").json()["running"]
    me.post(f"/api/chats/{cid}/stop")
    t.join(5)
    assert gw.left.wait(3) and one(got, "done")["stopped"] and finished(me)["error"] == "Stopped."
    assert len(gw.chat_requests()) == 1 and not me.get("/api/images").json()["images"]


def test_one_at_a_time_and_a_pc_that_is_away(app, me, gw):
    gw.hold.clear()
    make(app, me)
    gw.script = {"tool_calls": [call()], "content": ["Busy."]}
    say(me, chat(me))
    assert "already being made" in gw.chat_requests()[-1]["body"]["messages"][-1]["content"]
    gw.hold.set()
    finished(me)
    gw.refuse = (503, {"error": {"message": "The PC is asleep."}})
    evs = say(me, chat(me))
    assert "The PC is asleep." in gw.chat_requests()[-1]["body"]["messages"][-1]["content"] and one(evs, "delta")["text"] == "Busy."


@pytest.mark.parametrize("args", ['{"prompt": 5}', "[]", "nope", '{"prompt": "a tree", "model": "wan22"}', '{"prompt": "a tree", "shape": "Round"}', '{"prompt": "a tree", "count": 9}', "{}"])
def test_wrong_arguments_draw_nothing(app, me, gw, args):
    gw.script = {"tool_calls": [{"name": "make_image", "arguments": args}], "content": ["Hm."]}
    assert one(say(me, chat(me)), "done")
    assert not gw.jobs and gw.chat_requests()[-1]["body"]["messages"][-1]["content"].startswith(("Error", "Not made"))


def test_a_text_that_says_what_must_not_be_there_goes_back_once(app, me, gw):
    gw.script = {"tool_calls": [call(prompt="A tree without leaves, full of grapes"), call(prompt="A tree without leaves, full of grapes")]}
    one(say(me, chat(me)), "drawn")
    assert len(gw.jobs) == 1                                                          # the second time it is drawn as it is
    gw.script = {"tool_calls": [call(prompt='A shop with a sign that says "no dogs"')]}
    one(say(me, chat(me)), "drawn")
    assert len(gw.jobs) == 2                                                          # words on a sign don't count


def test_loading_the_chat_model_shows(app, me, gw):
    gw.model = {**gw.model, "model": "coder", "state": "switching", "stage": "loading", "progress": 0.4}
    phases = [d for e, d in say(me, chat(me), "Hello") if e == "phase"]
    assert phases[0]["loading"] and phases[0]["phase"] == "waiting" and phases[1]["phase"] == "writing"
    gw.model = {**gw.model, "state": "ready"}
    assert "loading" not in next(d for e, d in say(me, chat(me), "Hello") if e == "phase")
