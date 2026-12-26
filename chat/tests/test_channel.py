"""The sealed channel (coder/channel.py; chat/ENCRYPTION.md "On the way"): nothing readable outside it, no request twice, and everything behind it works as
before. Made-up text only. Human-owned."""
from __future__ import annotations

import base64
import json

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from coder import channel
from coder.app import create_app
from coder.vault import _aad, _derive

WORD = "zeepaardjekaas"
H = {"X-Coder": "1"}


class Browser:
    """tunnel.js in Python."""

    def __init__(self, c: TestClient) -> None:
        self.c, self.n = c, 0
        mine = ec.generate_private_key(ec.SECP256R1())
        r = c.post("/api/channel", headers=H, json={"key": base64.b64encode(mine.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)).decode()})
        assert r.status_code == 200, r.text
        self.id = r.json()["id"]
        shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(r.json()["key"])))
        self.up, self.down = (AESGCM(_derive(shared, f"channel {w} {self.id}")) for w in ("up", "down"))

    def pack(self, method, path, body=b"", headers=H, n=None) -> bytes:
        n = self.n if n is None else n
        head = json.dumps({"m": method, "p": path, "h": headers}).encode()
        text = len(head).to_bytes(4, "big") + len(body).to_bytes(4, "big") + head + body
        num = n.to_bytes(8, "big")
        return num + self.up.encrypt(bytes(4) + num, text + bytes(-len(text) % 256), _aad("channel", "up", self.id))

    def post(self, raw):
        return self.c.post("/api/sealed", headers={**H, "X-Channel": self.id}, content=raw)

    def open(self, raw: bytes, n: int):
        at, i, out = 0, 0, []
        while at < len(raw):
            size = int.from_bytes(raw[at:at + 4], "big")
            text = self.down.decrypt(i.to_bytes(4, "big") + n.to_bytes(8, "big"), raw[at + 4:at + 4 + size], _aad("channel", "down", self.id))
            assert len(text) % 256 == 0, "the length tells nothing"
            out.append((text[0], text[5:5 + int.from_bytes(text[1:5], "big")]))
            at, i = at + 4 + size, i + 1
        assert [k for k, _ in out[:1]] == [0] and out[-1][0] == 2, "a head first, and an end"
        return json.loads(out[0][1]), b"".join(d for k, d in out if k == 1)

    def ask(self, method, path, body=None):
        raw = self.pack(method, path, json.dumps(body).encode() if body is not None else b"", {**H, "content-type": "application/json"} if body is not None else H)
        r = self.post(raw)
        n, self.n = self.n, self.n + 1
        assert r.status_code == 200, r.text
        assert WORD.encode() not in raw + r.content and b'"error"' not in r.content
        head, data = self.open(r.content, n)
        return head["status"], json.loads(data) if data[:1] in b"{[" and data else data


@pytest.fixture()
def app(tmp_path):
    return create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0", "DEVICE_GATE": "0", "SEALED_ONLY": "1"})


@pytest.fixture()
def b(app):
    with TestClient(app) as c:
        me = Browser(c)
        assert me.ask("POST", "/api/login", {"username": "cedric", "password": "admin-password-123"})[0] == 200
        assert "coder_session" in c.cookies, "the browser keeps the session, so the cookie is outside"
        yield me


def test_everything_works_inside_and_nothing_shows_outside(b):
    status, chat = b.ask("POST", "/api/chats", {"profile": "general"})
    assert status == 201
    assert b.ask("PATCH", f"/api/chats/{chat['id']}", {"title": WORD})[0] == 200
    assert b.ask("GET", f"/api/chats/{chat['id']}")[1]["title"] == WORD
    assert b.ask("GET", "/api/chats")[1][0]["title"] == WORD
    assert b.ask("GET", "/api/messages/1/export?format=nonsense")[0] in (400, 404)
    assert b.ask("DELETE", f"/api/chats/{chat['id']}") == (204, b"")
    assert b.ask("GET", "/api/none")[0] == 404


def test_outside_the_channel_is_refused(b):
    for method, path in (("GET", "/api/chats"), ("GET", "/api/me"), ("POST", "/api/login"), ("GET", "/api/images"), ("GET", "/api/files/1"), ("POST", "/api/chats")):
        r = b.c.request(method, path, headers=H)
        assert r.status_code == 426 and "again" in r.json()["error"], path
    assert b.c.get("/").status_code == 200 and b.c.get("/healthz").status_code == 200


def test_every_route_is_covered(app):
    paths = {r.path for r in app.routes if getattr(r, "path", "").startswith("/api")}
    assert set(channel.PLAIN) <= paths and len(paths) > 30
    with TestClient(app) as c:
        for r in app.routes:
            if getattr(r, "path", "").startswith("/api") and r.path not in channel.PLAIN:
                for m in r.methods - {"HEAD"}:
                    assert c.request(m, r.path.replace("{", "").replace("}", "").replace(":int", ""), headers=H).status_code == 426, (m, r.path)


def test_a_request_counts_once(b):
    raw = b.pack("POST", "/api/chats", b"{}", {**H, "content-type": "application/json"})
    assert b.post(raw).status_code == 200
    r = b.post(raw)
    assert r.status_code == 409 and r.json() == {"error": "channel"}, "sent again by somebody in between"
    b.n += 1
    assert len(b.ask("GET", "/api/chats")[1]) == 1


def test_changed_or_foreign_requests_do_nothing(b):
    raw = bytearray(b.pack("GET", "/api/chats"))
    raw[40] ^= 1
    assert b.post(bytes(raw)).status_code == 409
    other = Browser(b.c)
    assert b.post(other.pack("GET", "/api/chats")).status_code == 409, "another channel's"
    assert b.post(b"").status_code == 409 and b.post(b"x" * 50).status_code == 409
    for path in ("/login", "/api/enter", "/api/sealed", "/api/channel", "/static/../api/me", "http://x/api/me", "/api/me\r\nx: y", "/%61pi/enter", "/api/%65nter"):
        assert b.post(b.pack("GET", path)).status_code == 409, path
        b.n += 1
    assert b.c.post("/api/channel", headers=H, json={"key": "x"}).status_code == 400


def test_the_inside_cannot_speak_for_the_outside(b):
    """Cookies and addresses come from the real request only."""
    raw = b.pack("GET", "/api/me", headers={**H, "cookie": "coder_session=x", "cf-connecting-ip": "1.2.3.4", "host": "evil"})
    head, data = b.open(b.post(raw).content, b.n)
    assert head["status"] == 200 and json.loads(data)["username"] == "cedric"
    b.n += 1
    no_header = b.pack("POST", "/api/chats", b"{}", {"content-type": "application/json"})
    assert b.open(b.post(no_header).content, b.n)[0]["status"] == 403, "the CSRF rule still counts"


def test_too_big(b):
    r = b.post(b"x" * (channel.MOST + 1))
    assert r.status_code == 413 and "too big" in r.json()["error"]


def test_a_stranger_sees_the_locked_page(tmp_path):
    a = create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "DEVICE_GATE": "1", "SEALED_ONLY": "1"})
    with TestClient(a) as c:
        for path in ("/api/channel", "/api/sealed", "/api/chats"):
            r = c.post(path, headers=H, json={})
            assert r.status_code == 404 and "<html" in r.text, path


def test_channels_go_away():
    now = [0.0]
    cs = channel.Channels(clock=lambda: now[0])
    key = base64.b64encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)).decode()
    first, _ = cs.make(key)
    now[0] = channel.IDLE - 1
    assert cs.get(first)
    now[0] += channel.IDLE + 1
    assert cs.get(first) is None and cs.get("") is None
    second, _ = cs.make(key)
    assert list(cs._all) == [second]
    ch = cs.get(second)
    assert ch.first_time(3) and ch.first_time(1) and not ch.first_time(3)
    assert all(ch.first_time(n) for n in range(10, 4000)) and not ch.first_time(2), "too old"
    with pytest.raises(InvalidTag):
        ch.up.decrypt(bytes(12), ch.frame(1, 0, 1, b"x")[4:], ch.up_aad)


def test_an_invited_person_has_a_channel_too(tmp_path):
    """The invite page sends a new password before the browser is a device."""
    a = create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "cedric", "ADMIN_PASSWORD": "admin-password-123", "DEVICE_GATE": "1", "SECURE_COOKIES": "0", "SEALED_ONLY": "1",
                    "ORIGIN": "https://dewdrop.example"})
    with TestClient(a) as c:
        token = a.state.db.create_invite(["chat"])["token"]
        assert c.post("/api/enter", headers=H, json={"token": token}).status_code < 300
        b = Browser(c)
        assert b.ask("GET", "/api/chats")[0] == 404, "an invite opens the invite page only"
        assert b.ask("POST", "/api/invites/accept", {"token": token, "username": "mam", "password": WORD + "-12345"})[0] < 300
        assert b.ask("GET", "/api/me")[1]["username"] == "mam"
