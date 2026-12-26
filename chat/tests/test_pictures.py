"""Pictures in a chat (chat/SPEC.md §16.7): what the model gets, what is kept, what is refused. Human-owned."""
from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from coder import context, files
from test_accept_core import H, client, gw, invite_user, login, make_client, new_chat, send  # noqa: F401


def photo(size=(64, 48), colour="red", fmt="JPEG", place=False) -> bytes:
    out, extra = io.BytesIO(), {}
    if place:
        e = Image.Exif()
        e[0x010F] = "SecretCamera"
        e[0x0112] = 6                                      # "turn me a quarter"
        extra = {"exif": e}
    Image.new("RGB", size, colour).save(out, fmt, **extra)
    return out.getvalue()


def add(c, name="IMG_1.jpg", data=None):
    return c.post("/api/files", files={"file": (name, data or photo(), "application/octet-stream")}, headers=H)


def last(gw):  # noqa: F811
    return gw.chat_requests()[-1]["body"]["messages"][-1]["content"]


def seen(content) -> list[bytes]:
    return [base64.b64decode(p["image_url"]["url"].split(",", 1)[1]) for p in content if p["type"] == "image_url"] if isinstance(content, list) else []


def test_only_a_clean_smaller_copy_is_kept():
    jpeg, tokens = files.picture(photo((3000, 2000), place=True))
    im = Image.open(io.BytesIO(jpeg))
    assert (im.format, im.size, tokens) == ("JPEG", (1024, 1536), 32 * 48 + 2) and not im.getexif() and b"SecretCamera" not in jpeg
    for bad in (b"", b"GIF89a", b"%PDF-1.4", photo()[:200]):
        with pytest.raises(files.FileError) as e:
            files.picture(bad)
        assert e.value.status == 415


def test_the_model_sees_the_picture_and_the_text(client, gw):  # noqa: F811
    login(client)
    r = add(client, "../IMG_1.PNG", photo((640, 320), fmt="PNG"))
    f = r.json()
    assert r.status_code == 201 and (f["name"], f["kind"], f["tokens"]) == ("IMG_1.jpg", "image", 202)
    d = client.get(f"/api/files/{f['id']}")
    assert d.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(d.content)).size == (640, 320)
    assert invite_user(client, "anna", ["chat"]).get(f"/api/files/{f['id']}").status_code == 404
    cid = new_chat(client)
    send(client, cid, "what is this?", files=[f["id"]])
    assert [p["type"] for p in last(gw)] == ["image_url", "text"] and seen(last(gw)) == [d.content]
    assert last(gw)[1]["text"] == "what is this?\n\nFile IMG_1.jpg: (picture)"
    send(client, cid, "and the colour?")                    # it stays in view for the next question
    sent = gw.chat_requests()[-1]["body"]["messages"]
    assert last(gw) == "and the colour?" and sum(len(seen(m["content"])) for m in sent) == 1
    assert client.get(f"/api/chats/{cid}").json()["title"] == "what is this?"
    msg = client.get(f"/api/chats/{cid}").json()["messages"][0]
    assert msg["files"] == [{"id": f["id"], "name": "IMG_1.jpg", "size": len(d.content), "kind": "image"}] and "base64" not in msg["content"]


def test_a_picture_without_words(client, gw):  # noqa: F811
    login(client)
    cid = new_chat(client)
    send(client, cid, "", files=[add(client).json()["id"]])
    assert len(seen(last(gw))) == 1 and client.get(f"/api/chats/{cid}").json()["title"] == "A picture"


def test_only_the_newest_six_go_along(client, gw):  # noqa: F811
    login(client)
    cid, ids = new_chat(client), [add(client, data=photo(colour=(i * 30, 0, 0))).json()["id"] for i in range(7)]
    r = client.post(f"/api/chats/{cid}/messages", json={"content": "x", "files": ids}, headers=H)
    assert r.status_code == 400 and "6 pictures" in r.json()["error"]
    send(client, cid, "one", files=ids[:3])
    send(client, cid, "two", files=ids[3:])
    got = [p for m in gw.chat_requests()[-1]["body"]["messages"] for p in seen(m["content"])]
    assert got == [client.get(f"/api/files/{i}").content for i in ids[1:]]


def test_clear_source_says_no(client):  # noqa: F811
    login(client)
    cid = client.post("/api/chats", json={"profile": "evidence"}, headers=H).json()["id"]
    r = client.post(f"/api/chats/{cid}/messages", json={"content": "x", "files": [add(client).json()["id"]]}, headers=H)
    assert r.status_code == 400 and "Clear Source" in r.json()["error"] and not client.get(f"/api/chats/{cid}").json()["messages"]


def test_gone_is_gone(client):  # noqa: F811
    login(client)
    db, cid = client.app.state.db, new_chat(client)
    kept, sent, back = (add(client).json()["id"] for _ in range(3))
    send(client, cid, "x", files=[sent])
    assert client.delete(f"/api/files/{sent}", headers=H).status_code == 404, "it was sent: it goes with its chat"
    assert client.delete(f"/api/files/{back}").status_code == 403, "X-Coder needed"
    assert invite_user(client, "anna", ["chat"]).delete(f"/api/files/{back}", headers=H).status_code == 404
    assert client.delete(f"/api/files/{back}", headers=H).status_code == 200 and db.get_file(back) is None
    client.delete(f"/api/chats/{cid}", headers=H)
    assert db.get_file(sent) is None and db.get_file(kept) is not None
    db.delete_unsent("cedric", before="2000-01-01")
    assert db.get_file(kept) is not None
    db.delete_unsent("cedric", before="2999-01-01")
    assert db.get_file(kept) is None


def test_the_count_before_the_model_has_answered(client):  # noqa: F811
    login(client)
    db, cid = client.app.state.db, new_chat(client)
    before = context.used(db, db.get_chat(cid, "cedric"))
    mid = db.add_message(cid, "user", "x")
    db.add_message_files(mid, [add(client).json()["id"]])
    assert before + 1400 < context.used(db, db.get_chat(cid, "cedric")) < before + 1700
