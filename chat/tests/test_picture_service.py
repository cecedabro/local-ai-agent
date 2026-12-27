"""The picture service for Claude sessions (chat/SPEC.md §25) and its command (mac/dewdrop-pictures). Made-up words and one-colour pictures only. Human-owned."""
from __future__ import annotations

import base64
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from coder.pictures import create_app
from fake_images import Engine, png

KEY = "k" * 40
SECRET = "purple-walrus"
COMMAND = Path(__file__).parents[2] / "mac" / "dewdrop-pictures"


@pytest.fixture()
def gw():
    g = Engine()
    g.start()
    yield g
    g.hold.set()
    g.stop()


def settings(gw) -> dict:
    return {"GATEWAY_URL": gw.url + "/v1", "GATEWAY_KEY": "own-key", "ADMIN_USER": "cedric", "PICTURES_KEY": KEY, "HOME_CA": ""}


@pytest.fixture()
def c(gw):
    with TestClient(create_app(settings(gw)), headers={"Authorization": f"Bearer {KEY}"}) as client:
        yield client


def events(r) -> list[dict]:
    assert r.status_code == 200, r.text
    return [json.loads(line) for line in r.text.splitlines()]


def test_a_picture(c, gw):
    seen = events(c.post("/v1/pictures", json={"prompt": f"{SECRET} lemon", "seed": 7}))
    assert seen[0]["stage"] == "waiting" and {"stage": "sampling", "at": 3, "of": 8} in seen
    assert base64.b64decode(seen[-1]["png"]) == png()
    assert seen[-1]["settings"]["seed"] == 7 and seen[-1]["settings"]["model"] == "z-image-turbo"
    assert gw.jobs[0]["prompt"] == f"{SECRET} lemon" and gw.jobs[0]["count"] == 1
    assert gw.picks == []                                        # that is for people; the job itself waits for its model


@pytest.mark.parametrize("headers", [{"Authorization": ""}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Bearer {KEY}x"}, {"Authorization": "Bearer é".encode()}])
def test_strangers(c, gw, headers):
    assert c.post("/v1/pictures", json={"prompt": "a lemon"}, headers=headers).status_code == 401
    assert c.get("/v1/options", headers=headers).status_code == 401
    assert gw.jobs == []


def test_no_start_without_a_real_key(gw):
    for bad in ({"PICTURES_KEY": ""}, {"PICTURES_KEY": "short"}, {"ADMIN_USER": ""}):
        with pytest.raises(ValueError):
            create_app({**settings(gw), **bad})


def test_the_fixed_rules_hold_here_too(c, gw):
    r = c.post("/v1/pictures", json={"prompt": "naked child"})
    assert r.status_code == 422 and "under 18" in r.json()["error"]
    photo = base64.b64encode(png()).decode()
    r = c.post("/v1/pictures", json={"prompt": "remove her dress", "photo": photo})
    assert r.status_code == 422 and "photo" in r.json()["error"]
    assert gw.jobs == []


def test_only_models_without_conditions(c, gw):
    o = c.get("/v1/options").json()
    assert {m["id"] for m in o["models"]} == {"z-image-turbo", "z-image", "flux2-klein"}
    assert not any(m["video"] for m in o["models"])
    for model in ("krea2-turbo", "flux3-klein", "wan22"):
        assert c.post("/v1/pictures", json={"prompt": "a lemon", "model": model}).status_code == 422
    assert gw.jobs == []


def test_editing(c, gw):
    seen = events(c.post("/v1/pictures", json={"prompt": "an onion instead of the lemon", "photo": base64.b64encode(png()).decode()}))
    assert seen[-1]["settings"]["model"] == "flux2-klein" and gw.jobs[0]["photo"]


@pytest.mark.parametrize("body, code", [(b"no", 400), (b"[]", 400), (b'{"prompt": "a", "count": 4}', 422), (b'{"prompt": "a", "files": {}}', 422), (b"{}", 422),
                                        (b'{"prompt": "a", "photo": "/etc/passwd"}', 422), (b'"' + b"x" * 10_000_001 + b'"', 413)])
def test_what_is_refused(c, gw, body, code):
    assert c.post("/v1/pictures", content=body).status_code == code
    assert gw.jobs == []


def test_nothing_else_is_here(c):
    for path in ("/", "/docs", "/openapi.json", "/login", "/api/images", "/api/chats", "/static/js/app.js"):
        assert c.get(path).status_code == 404


def test_an_error_is_told_and_the_words_stay_out_of_the_log(c, gw, caplog):
    caplog.set_level(logging.DEBUG)
    gw.refuse = (503, {"error": {"message": "An agent is working."}})
    assert events(c.post("/v1/pictures", json={"prompt": f"{SECRET} lemon"}))[-1] == {"error": "An agent is working."}
    assert SECRET not in caplog.text


# ---------------------------------------------------------------- over a real connection, as the command does it

@pytest.fixture()
def live(gw):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(settings(gw)), host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run)
    t.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    gw.hold.set()
    server.should_exit = True
    t.join(10)


def run(url: str, *args: object, key: str = KEY) -> subprocess.CompletedProcess:
    env = {**os.environ, "DEWDROP_PICTURES_URL": url, "DEWDROP_PICTURES_KEY": key, "DEWDROP_PICTURES_PAUSES": "0,0"}
    return subprocess.run([sys.executable, str(COMMAND), *map(str, args)], env=env, capture_output=True, text=True, timeout=60)


def test_a_list_and_going_on_after_a_stop(live, gw, tmp_path):
    (tmp_path / "list").write_text("# fruit\nlemon: a whole lemon\n\negg: one egg: brown\nbad: naked child\n")
    r = run(live, "make", tmp_path / "list", tmp_path / "out", "--around", "{item}, dark background", "--model", "z-image", "--steps", 25)
    assert r.returncode == 1 and "Failed: bad" in r.stdout and KEY not in r.stdout + r.stderr
    assert sorted(f.name for f in (tmp_path / "out").iterdir()) == ["egg.png", "lemon.png"]
    assert (tmp_path / "out" / "egg.png").read_bytes() == png()
    assert [j["prompt"] for j in gw.jobs] == ["a whole lemon, dark background", "one egg: brown, dark background"]
    assert {(j["seed"], j["steps"], j["model"]["recipe"]) for j in gw.jobs} == {(7, 25, "z-image")}
    (tmp_path / "list").write_text("lemon: a whole lemon\negg: one egg\n")
    r = run(live, "make", tmp_path / "list", tmp_path / "out")
    assert r.returncode == 0 and r.stdout.count("already there") == 2 and len(gw.jobs) == 2


def test_it_tries_again_and_stops_when_the_pc_is_away(live, gw, tmp_path):
    gw.refuse = (503, {"error": {"message": "The PC is away."}})
    (tmp_path / "list").write_text("a: a\nb: b\nc: c\n")
    r = run(live, "make", tmp_path / "list", tmp_path / "out")
    assert r.returncode == 1 and "Two pictures in a row" in r.stdout
    assert [j["prompt"] for j in gw.jobs] == ["a", "a", "a", "b", "b", "b"] and not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize("text", ["../x: a", "no colon", "a/b: c", "a:", "a: b\nA: c", ".x: a"])
def test_a_wrong_list_makes_nothing(live, gw, tmp_path, text):
    (tmp_path / "list").write_text(text)
    assert run(live, "make", tmp_path / "list", tmp_path / "out").returncode == 1
    assert gw.jobs == []


def test_a_wrong_key(live, gw):
    r = run(live, "options", key="x" * 40)
    assert r.returncode == 1 and "unknown key" in r.stderr
    assert json.loads(run(live, "options").stdout)["models"]


def test_leaving_stops_the_drawing(live, gw):
    gw.hold.clear()
    with socket.create_connection(live.removeprefix("http://").split(":")) as s:
        body = b'{"prompt": "a lemon"}'
        s.sendall(b"POST /v1/pictures HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + KEY.encode() + b"\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        s.settimeout(10)
        while b"sampling" not in s.recv(4096):
            pass
    assert gw.left.wait(10)
