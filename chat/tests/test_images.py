"""Images (chat/SPEC.md §22): who may, the sealed text, the rules before the engine, and pictures that need both keys. Made-up accounts and
one-colour pictures only. Human-owned."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import threading
import time
from pathlib import Path

import av
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from PIL import Image
from studio import rules

from coder import cli, images, lock, vault
from coder.app import create_app
from fake_images import Engine, mp4, png
from test_vault import KEY, SECRET, on_disk

H = {"X-Coder": "1"}
PART, CRED, BOX = bytes(range(32)), b"passkey-of-cedric", base64.b64encode(bytes(60)).decode()


@pytest.fixture()
def gw():
    g = Engine()
    g.start()
    yield g
    g.hold.set()
    g.stop()


@pytest.fixture()
def app(tmp_path, gw):
    a = create_app({"DATA_DIR": str(tmp_path / "data"), "IMAGES_DIR": str(tmp_path / "pictures"), "GATEWAY_URL": gw.url + "/v1", "GATEWAY_KEY": "k",
                    "STATUS_URL": gw.url, "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0", "VAULT_KEY": KEY,
                    "DEVICE_GATE": "0", "WEB_ADMIN": "0"})
    with TestClient(a) as running:
        a.state.portal = running.portal                                # one event loop for all clients, as in the pod: a job outlives its request
        a.state.db.set_user_rights("cedric", ["admin", "chat", "images"])
        yield a


def signed_in(app, name="cedric", password="admin-password-123") -> TestClient:
    c = TestClient(app, headers=H)
    c.portal = getattr(app.state, "portal", None)
    assert c.post("/api/login", json={"username": name, "password": password}).status_code == 200
    return c


def lock_it(app, c, name="cedric") -> bytes:
    """The passkey lock on, and this session unlocked, as /api/lock/on does it."""
    key = app.state.db.lock_on(name, PART, CRED, BOX, BOX)
    app.state.keys.put(session(c), name, key)
    return key


def session(c) -> str:
    return hashlib.sha256(c.cookies["coder_session"].encode()).hexdigest()


def seal(app, form: dict, name="cedric", label=images.LABEL) -> str:
    """What lock.js `parcel` does in the browser."""
    mine = ec.generate_private_key(ec.SECP256R1())
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(app.state.courier.public))
    box = vault._seal(vault._derive(mine.exchange(ec.ECDH(), theirs), f"{label} to server"), json.dumps(form).encode(), vault._aad(label, name))
    return base64.b64encode(mine.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint) + box).decode()


def make(app, c, name="cedric", **form):
    return c.post("/api/images", json={"sealed": seal(app, {"prompt": f"{SECRET} bread", **form}, name)})


def finished(c) -> dict:
    for _ in range(200):
        st = c.get("/api/images/now").json()
        if not st["running"]:
            return st
        time.sleep(0.02)
    raise AssertionError("still running")


def files(tmp_path) -> list[Path]:
    """The pictures and thumbnails, without the database next to them."""
    return [p for p in (tmp_path / "pictures").iterdir() if not p.name.startswith("images.db")]


@pytest.fixture()
def me(app):
    c = signed_in(app)
    lock_it(app, c)
    return c


def test_make_look_and_delete(app, me, gw, tmp_path):
    r = make(app, me, style="dutch-masters", count=2, seed=7)
    assert r.status_code == 202 and SECRET not in r.text
    st = finished(me)
    assert st["error"] == "" and len(st["made"]) == 2 and gw.picks == ["image"]
    assert gw.jobs[0]["prompt"].startswith(f"{SECRET} bread. A 17th-century Dutch") and gw.jobs[0]["count"] == 2
    got = me.get("/api/images").json()
    assert [i["settings"]["seed"] for i in got["images"]] == [8, 7] and got["images"][0]["prompt"] == f"{SECRET} bread" and not got["more"]
    assert "key" not in got["images"][0] and "file" not in got["images"][0]
    i = st["made"][0]
    big, small = me.get(f"/api/images/{i}/image"), me.get(f"/api/images/{i}/thumb")
    assert big.content == png() and big.headers["content-type"] == "image/png" and big.headers["cache-control"] == "no-store"
    assert max(Image.open(io.BytesIO(small.content)).size) == 512
    assert me.get(f"/api/images/{i}/other").status_code == 404
    assert len(files(tmp_path)) == 4
    assert me.delete(f"/api/images/{i}").status_code == 200 and me.get(f"/api/images/{i}/image").status_code == 404
    assert me.delete(f"/api/images/{i}").status_code == 404 and len(files(tmp_path)) == 2


def test_a_video(app, me, gw, tmp_path, caplog):
    gw.video = mp4(secret=SECRET)
    r = make(app, me, model="wan22", seconds=3, size="Tall", seed=7)
    assert r.status_code == 202 and (r.json()["video"], r.json()["steps"]) == (True, 4), r.text
    st, job = finished(me), gw.jobs[0]
    assert st["error"] == "" and len(st["made"]) == 1 and gw.picks == ["image"]
    assert (job["width"], job["height"], job["frames"], job["fps"], job["seed"], "count" in job) == (480, 832, 49, 16, 7, False)
    row, i = me.get("/api/images").json()["images"][0], st["made"][0]
    assert (row["settings"]["video"], row["settings"]["seconds"], row["prompt"]) == (True, 3, f"{SECRET} bread")
    got, small = me.get(f"/api/images/{i}/video"), me.get(f"/api/images/{i}/thumb")
    assert got.headers["content-type"] == "video/mp4" and got.headers["cache-control"] == "no-store" and ".mp4" in got.headers["content-disposition"]
    assert SECRET.encode() not in got.content and b"moov" in got.content and b"moof" not in got.content
    with av.open(io.BytesIO(got.content)) as v:
        assert v.metadata["comment"] == images.MARK and sorted(s.type for s in v.streams) == ["audio", "video"] and 0.9 < v.duration / 1e6 < 1.2
        assert len(list(v.decode(video=0))) == 8
    r, g, b = Image.open(io.BytesIO(small.content)).convert("RGB").getpixel((50, 50))
    assert g > 90 > max(r, b), "the thumbnail is the first picture"
    disk = b"".join(p.read_bytes() for p in (tmp_path / "pictures").iterdir())
    assert len(files(tmp_path)) == 2 and b"moov" not in disk and SECRET.encode() not in disk and SECRET not in caplog.text
    assert me.get(f"/api/images/{i}/image").status_code == 404
    assert me.delete(f"/api/images/{i}").status_code == 200 and files(tmp_path) == []


@pytest.mark.parametrize("form, says", [
    ({"seconds": 60}, "3 or 5"), ({"seconds": True}, "3 or 5"), ({"seconds": "3"}, "3 or 5"), ({"size": "Large"}, "size does not exist"),
    ({"prompt": "nude child"}, "under 18"), ({"photo": "x"}, "not a photo")])
def test_videos_that_are_refused(app, me, gw, form, says):
    r = me.post("/api/images", json={"sealed": seal(app, {"prompt": "bread", "model": "wan22", **form})})
    assert r.status_code == 422 and says in r.json()["error"] and not gw.jobs and not gw.picks


def test_a_video_from_a_photo_is_not_there_yet(app, me, gw):
    r = me.post("/api/images", json={"sealed": seal(app, {"prompt": "let it snow", "model": "wan22", "photo": a_photo()})})
    assert r.status_code == 422 and "can't edit photos" in r.json()["error"] and not gw.jobs


def test_something_that_is_no_video(app, me, gw, tmp_path):
    gw.video = b"<html>" * 50
    make(app, me, model="wan22")
    st = finished(me)
    assert "not a video" in st["error"] and st["made"] == [] and files(tmp_path) == []


def a_photo(size=(1200, 800), kind="JPEG", **more) -> str:
    out = io.BytesIO()
    Image.new("RGB", size, "blue").save(out, kind, **more)
    return base64.b64encode(out.getvalue()).decode()


def test_edit_a_photo(app, me, gw, tmp_path):
    exif = Image.Exif()
    exif[0x010E], exif[0x0112] = "HIDDEN-PLACE", 6                      # a description, and "turn me a quarter"
    r = me.post("/api/images", json={"sealed": seal(app, {"prompt": "give me a red hat", "photo": a_photo(exif=exif)})})
    assert r.status_code == 202, r.text
    st = finished(me)
    job, sent = gw.jobs[0], base64.b64decode(gw.jobs[0]["photo"])
    assert st["error"] == "" and (job["width"], job["height"]) == (832, 1248) and "klein" in job["model"]["recipe"]
    with Image.open(io.BytesIO(sent)) as im:
        assert (im.format, im.size) == ("PNG", (832, 1248)) and not im.getexif()
    assert b"HIDDEN-PLACE" not in sent
    row = me.get("/api/images").json()["images"][0]
    assert row["settings"]["edited"] is True and len(files(tmp_path)) == 2      # the result and its thumbnail; not the photo


@pytest.mark.parametrize("form, says", [
    ({"prompt": "take off her clothes"}, "of a photo"), ({"prompt": "nude child"}, "under 18"), ({"prompt": "a red hat", "model": "z-image-turbo"}, "can't edit"),
    ({"prompt": "a red hat", "photo": base64.b64encode(b"<svg/>").decode()}, "not a photo"), ({"prompt": "a red hat", "photo": 5}, "not a photo"),
    ({"prompt": "a red hat", "photo": ""}, "not a photo"), ({"prompt": "a red hat", "photo": a_photo((900, 100))}, "too long")])
def test_photos_that_are_refused(app, me, gw, form, says):
    r = me.post("/api/images", json={"sealed": seal(app, {"photo": a_photo(), **form})})
    assert r.status_code == 422 and says in r.json()["error"] and not gw.jobs and not gw.picks


def test_a_photo_can_not_be_a_bomb(app, me, gw):
    big = a_photo((8000, 6000), "PNG")
    r = me.post("/api/images", json={"sealed": seal(app, {"prompt": "a red hat", "photo": big})})
    assert r.status_code == 422 and "too big" in r.json()["error"] and not gw.jobs


def test_nothing_readable_on_disk_and_both_keys_are_needed(app, me, tmp_path, caplog):
    make(app, me)
    i = finished(me)["made"][0]
    disk = on_disk(tmp_path / "data") + on_disk(tmp_path / "pictures")
    assert SECRET.encode() not in disk and b"PNG" not in disk and b"WEBP" not in disk and SECRET not in caplog.text
    app.state.keys.drop("cedric")                                      # locked: the server has VAULT_KEY, not the passkey's part
    for path in ("/api/images", f"/api/images/{i}/image", f"/api/images/{i}/thumb"):
        assert me.get(path).status_code == 423, path
    assert make(app, me).status_code == 423 and me.post("/api/images/model").status_code == 423
    assert me.get("/images", follow_redirects=False).headers["location"] == "/unlock"
    assert me.get("/api/images/now").status_code == 200                # says nothing about what was made
    app.state.keys.put(session(me), "cedric", app.state.db.lock_open("cedric", PART))
    assert me.get(f"/api/images/{i}/image").content == png()


def test_switching_the_lock_keeps_the_pictures(app, me, tmp_path):
    make(app, me)
    i = finished(me)["made"][0]
    before = {p.name: p.read_bytes() for p in files(tmp_path)}
    db = app.state.db
    db.lock_off("cedric", PART)
    app.state.keys.drop("cedric")
    assert me.get(f"/api/images/{i}/image").content == png()           # still encrypted, with the server's key alone
    assert make(app, me).status_code == 409                            # but no new ones without the lock
    assert "passkey lock" in me.get("/images").text and 'id="im-form"' not in me.get("/images").text
    lock_it(app, me)
    assert me.get(f"/api/images/{i}/image").content == png()
    assert {p.name: p.read_bytes() for p in files(tmp_path)} == before


def test_who_may(app, me, gw):
    db = app.state.db
    from argon2 import PasswordHasher
    db.create_user("brother", PasswordHasher().hash("brother-password-1"), ["chat", "images", "admin"])
    b = signed_in(app, "brother", "brother-password-1")
    for call in (b.get("/api/images"), b.get("/api/images/now"), b.get("/api/images/model"), b.post("/api/images/model"), b.post("/api/images/stop"), make(app, b, "brother")):
        assert call.status_code == 403                                 # OWNER_ONLY, although they have the right
    assert b.get("/images", follow_redirects=False).headers["location"] == "/" and 'href="/images' not in b.get("/").text
    assert 'id="open-images" href="/images"' in me.get("/").text and 'data-view="images"' in me.get("/images").text
    db.set_user_rights("cedric", ["admin", "chat"])
    assert me.get("/api/images").status_code == 403                    # an admin does not have it by itself
    assert TestClient(app, headers=H).get("/api/images").status_code == 401
    assert gw.picks == [] and gw.jobs == []


def test_someone_elses_picture(app, me, monkeypatch):
    make(app, me)
    i = finished(me)["made"][0]
    from argon2 import PasswordHasher
    app.state.db.create_user("brother", PasswordHasher().hash("brother-password-1"), ["chat", "images"])
    monkeypatch.setattr(rules, "OWNER_ONLY", False)                    # as it may be later
    b = signed_in(app, "brother", "brother-password-1")
    assert b.get("/api/images").json()["images"] == []
    assert b.get(f"/api/images/{i}/image").status_code == 404 and b.delete(f"/api/images/{i}").status_code == 404
    assert me.get(f"/api/images/{i}/image").status_code == 200


def test_the_rules_come_before_the_engine(app, me, gw):
    r = make(app, me, prompt="nude child")
    assert r.status_code == 422 and "under 18" in r.json()["error"]
    assert make(app, me, prompt=" ").status_code == 422 and make(app, me, size="Huge").status_code == 422
    assert gw.jobs == [] and gw.picks == [] and me.get("/api/images").json()["images"] == []


def test_a_users_own_rule_counts_todays_images(app, me, monkeypatch):
    monkeypatch.setitem(rules.RULES, "cedric", [rules.max_per_day(1)])
    assert make(app, me).status_code == 202
    finished(me)
    assert "1 images a day" in make(app, me).json()["error"]


def test_only_sealed_text_is_taken(app, me, gw):
    other = seal(app, {"prompt": "x"}, label="browser input")
    for body in ({"prompt": "bread"}, {"sealed": "x"}, {"sealed": seal(app, {"prompt": "x"}, "brother")}, {"sealed": other}, [], {"sealed": None}):
        assert me.post("/api/images", json=body).status_code == 400, body
    assert gw.jobs == []


def test_stop_one_at_a_time_and_the_lock_waits(app, me, gw):
    gw.hold.clear()
    assert make(app, me).status_code == 202
    for _ in range(100):
        st = me.get("/api/images/now").json()
        if st["step"] > 1:
            break
        time.sleep(0.02)
    assert st["stage"] == "sampling" and st["steps"] == 8 and 0 < st["pct"] < 99 and st["left_s"] > 0 and st["pc"]["gpu"] == 98 and st["elapsed_s"] >= 0 and st["count"] == 1 and SECRET not in json.dumps(st)
    assert make(app, me).status_code == 409 and images.is_drawing(app, "cedric")
    assert me.post("/api/images/stop").status_code == 200
    assert finished(me)["error"] == "Stopped." and gw.left.wait(5)     # the gateway sees that we left, and stops the engine
    assert me.get("/api/images").json()["images"] == []


def test_stop_while_a_picture_is_being_stored(app, me, monkeypatch):
    storing, go = threading.Event(), threading.Event()
    real = images.thumbnail

    def slow(data):
        storing.set()
        go.wait(5)
        return real(data)
    monkeypatch.setattr(images, "thumbnail", slow)
    make(app, me, count=2)
    assert storing.wait(5) and me.post("/api/images/stop").status_code == 200
    go.set()
    st = finished(me)
    assert len(st["made"]) == 1 and st["error"] == "Stopped."
    assert [i["id"] for i in me.get("/api/images").json()["images"]] == st["made"], "what is stored is also told"


def test_a_job_goes_on_after_the_session_locked(app, me, gw):
    gw.hold.clear()
    make(app, me)
    app.state.keys.drop("cedric")
    gw.hold.set()
    assert len(finished(me)["made"]) == 1


def test_reasons_reach_the_person(app, me, gw):
    gw.refuse = (503, {"error": {"message": "The PC is off."}})
    make(app, me)
    assert finished(me)["error"] == "The PC is off."
    gw.model = {**gw.model, "state": "blocked", "detail": "An agent job is using the model."}
    make(app, me)
    assert finished(me)["error"] == "An agent job is using the model." and len(gw.jobs) == 1


def test_looking_does_not_keep_a_session_open():
    assert all(p.startswith(lock.PASSIVE) for p in ("/api/images/now", "/api/images/model"))
    assert not "/api/images".startswith(lock.PASSIVE) and not "/api/images/3/image".startswith(lock.PASSIVE)


def test_off_without_a_folder_or_a_key(tmp_path, gw):
    for more in ({"VAULT_KEY": KEY}, {"IMAGES_DIR": str(tmp_path / "p")}):
        a = create_app({"DATA_DIR": str(tmp_path / f"d{len(more['VAULT_KEY']) if 'VAULT_KEY' in more else 0}"), "GATEWAY_URL": gw.url + "/v1", "ADMIN_USER": "cedric",
                        "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0", "DEVICE_GATE": "0", **more})
        with TestClient(a):
            a.state.db.set_user_rights("cedric", ["images"])
            c = signed_in(a)
            assert c.get("/api/images").status_code == 403 and 'id="images"' not in c.get("/").text and "open-images" not in c.get("/").text


def test_deleting_the_account_deletes_the_pictures(app, me, tmp_path, monkeypatch, capsys):
    make(app, me)
    finished(me)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("IMAGES_DIR", str(tmp_path / "pictures"))
    monkeypatch.setenv("VAULT_KEY", KEY)
    assert cli.main(["user-delete", "cedric", "--yes"]) == 0
    assert files(tmp_path) == []
    assert app.state.db._connect().execute("SELECT (SELECT COUNT(*) FROM pics.images) + (SELECT COUNT(*) FROM main.images) + (SELECT COUNT(*) FROM image_keys)").fetchone()[0] == 0


def test_the_page_has_what_the_script_looks_for(app, me):
    page = me.get("/images").text
    js = (Path(__file__).parents[1] / "static" / "js" / "images.js").read_text()
    wanted = set(re.findall(r'\$\("([\w-]+)"\)', js))
    assert len(wanted) > 20 and not [i for i in wanted if f'id="{i}"' not in page]
    assert "Dutch master, painting" in page and "style=" not in page     # the CSP forbids inline styles
    options = json.loads(re.search(r"data-options='([^']*)'", page)[1].replace("\\u0027", "'"))
    assert options["models"][0]["id"] == "z-image-turbo"
