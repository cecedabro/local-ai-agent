"""The Uncensored profile (chat/SPEC.md §19): its own right, its own model, and never by accident."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from coder import cli, profiles
from coder.app import create_app
from fake_gateway import FakeGateway

H = {"X-Coder": "1"}
READY = {"model": "uncensored", "state": "ready", "stage": "", "elapsed_s": 0, "expected_s": 0, "detail": "",
         "progress": None, "mb": None, "total_mb": None, "pc": None}


@pytest.fixture()
def gw():
    g = FakeGateway()
    g.model, g.picks = dict(READY), 0
    cls = g.server.RequestHandlerClass
    get, post = cls.do_GET, cls.do_POST

    def answer(h, code):
        body = json.dumps(g.model).encode()
        h.send_response(code)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)

    def do_get(h):
        return answer(h, 200) if h.path == "/v1/model" else get(h)

    def do_post(h):
        if h.path != "/v1/model":
            return post(h)
        h.rfile.read(int(h.headers["Content-Length"]))
        g.picks += 1
        return answer(h, 202)
    cls.do_GET, cls.do_POST = do_get, do_post
    g.start()
    yield g
    g.stop()


@pytest.fixture()
def app(tmp_path, gw):
    a = create_app({"DATA_DIR": str(tmp_path), "GATEWAY_URL": gw.url + "/v1", "GATEWAY_KEY": "k", "STATUS_URL": gw.url,
                    "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0",
                    "DEVICE_GATE": "0", "WEB_ADMIN": "0"})
    with TestClient(a):
        yield a


def signed_in(app) -> TestClient:
    c = TestClient(app, headers=H)
    assert c.post("/api/login", json={"username": "cedric", "password": "admin-password-123"}).status_code == 200
    return c


def give(app, *rights):
    app.state.db.set_user_rights("cedric", list(rights))


def new_chat(c, profile="uncensored"):
    return c.post("/api/chats", json={"profile": profile})


def test_an_admin_does_not_have_it_by_default(app, gw):
    c = signed_in(app)
    assert new_chat(c).status_code == 403
    assert c.get("/api/model").status_code == 403
    assert c.post("/api/model").status_code == 403
    assert c.get("/api/profiles/uncensored").status_code == 403
    assert 'data-profile="uncensored"' not in c.get("/").text + c.get("/profiles").text
    assert new_chat(c, "evidence").status_code == 201                   # admins keep the others
    assert gw.picks == 0
    assert TestClient(app, headers=H).get("/api/model").status_code == 401


def test_with_the_right(app, gw):
    give(app, "chat", "uncensored")
    c = signed_in(app)
    assert 'data-profile="uncensored"' in c.get("/").text and 'data-profile="uncensored"' in c.get("/profiles").text
    assert c.get("/api/model").json() == READY and gw.picks == 0        # looking doesn't load it
    assert c.post("/api/model").json() == READY and gw.picks == 1
    cid = new_chat(c).json()["id"]
    r = c.post(f"/api/chats/{cid}/messages", json={"content": "hi"})
    assert "event: done" in r.text
    assert gw.chat_requests()[-1]["body"]["model"] == "uncensored"


def test_other_profiles_ask_for_coder(app, gw):
    give(app, "chat", "evidence", "uncensored")
    c = signed_in(app)
    for profile in ("general", "evidence"):
        cid = new_chat(c, profile).json()["id"]
        c.post(f"/api/chats/{cid}/messages", json={"content": "hi"})
    assert {r["body"]["model"] for r in gw.chat_requests()} == {"coder"}


def test_with_a_picture_nothing_sexual_about_children(app, gw):
    """SPEC §16.7: the rule for making images, also for talking about a picture; and only while a picture is in view."""
    give(app, "uncensored")
    c = signed_in(app)
    cid, plain = new_chat(c).json()["id"], new_chat(c).json()["id"]
    from test_pictures import photo
    fid = c.post("/api/files", files={"file": ("a.jpg", photo(), "image/jpeg")}).json()["id"]
    say = lambda chat, text, ids=(): c.post(f"/api/chats/{chat}/messages", json={"content": text, "files": list(ids)}).status_code  # noqa: E731
    assert say(cid, "a nude child", [fid]) == 400 and not gw.chat_requests()
    assert say(cid, "what do you see?", [fid]) == 200
    assert isinstance(gw.chat_requests()[-1]["body"]["messages"][-1]["content"], list)
    assert say(cid, "a nude child") == 400, "the picture is still in view"
    assert len(gw.chat_requests()) == 1 and say(plain, "my child is 6, what do I cook?") == 200


def test_taking_the_right_away_closes_old_chats(app, gw):
    give(app, "chat", "uncensored")
    c = signed_in(app)
    cid = new_chat(c).json()["id"]
    give(app, "chat", "admin")
    assert c.post(f"/api/chats/{cid}/messages", json={"content": "hi"}).status_code == 403
    assert c.post(f"/api/chats/{cid}/compress").status_code == 403
    assert not gw.chat_requests()


def test_waiting_and_refused(app, gw):
    give(app, "chat", "uncensored")
    c = signed_in(app)
    gw.model.update(model="coder")
    cid = new_chat(c).json()["id"]
    assert "Waiting for the uncensored model" in c.post(f"/api/chats/{cid}/messages", json={"content": "hi"}).text


def test_the_gateways_reason_is_shown(app, tmp_path):
    class No(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = b'{"error": {"message": "An agent job is using the model.", "type": "model_unavailable"}}'
            self.send_response(503)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), No)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    app.state.settings.GATEWAY_URL = f"http://127.0.0.1:{srv.server_address[1]}/v1"
    give(app, "chat", "uncensored")
    c = signed_in(app)
    assert c.get("/api/model").json()["state"] == "unavailable"
    cid = new_chat(c).json()["id"]
    assert "An agent job is using the model." in c.post(f"/api/chats/{cid}/messages", json={"content": "hi"}).text
    srv.shutdown()
    srv.server_close()


def test_cli_user_rights(app, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert cli.main(["user-rights", "cedric", "--add", "uncensored"]) == 0
    assert "uncensored" in app.state.db.get_user("cedric")["rights"]
    assert cli.main(["user-rights", "cedric", "--remove", "uncensored"]) == 0
    assert "uncensored" not in app.state.db.get_user("cedric")["rights"]
    assert cli.main(["user-rights", "cedric", "--add", "root"]) == 2
    assert cli.main(["user-rights", "nobody"]) == 1
    assert cli.main(["user-rights", "cedric", "--remove", "admin,chat,evidence"]) == 2
    capsys.readouterr()


def test_allowed():
    assert profiles.allowed("general", ["admin"]) and profiles.allowed("evidence", ["admin"])
    assert not profiles.allowed("uncensored", ["admin", "chat"])
