"""The gate (chat/SPEC.md §18): only browsers with a device see Dewdrop. Human-owned."""
from __future__ import annotations

import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from coder import cli
from coder.app import create_app

H = {"X-Coder": "1"}
ADMIN = ("cedric", "admin-password-123")
ORIGIN = "https://dewdrop.example"


def settings(tmp_path, **over):
    s = {"DATA_DIR": str(tmp_path), "ADMIN_USER": ADMIN[0], "ADMIN_PASSWORD": ADMIN[1], "SECURE_COOKIES": "0",
         "DEVICE_GATE": "1", "WEB_ADMIN": "0", "ORIGIN": ORIGIN}
    s.update(over)
    return s


@pytest.fixture()
def app(tmp_path):
    a = create_app(settings(tmp_path))
    with TestClient(a):          # runs the lifespan: database + first admin
        yield a


def fresh(app) -> TestClient:
    return TestClient(app)


def run_cli(tmp_path, monkeypatch, capsys, *argv) -> tuple[int, str]:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ORIGIN", ORIGIN)
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def link_token(text: str) -> str:
    return re.search(r"#([A-Za-z0-9_-]{20,})", text).group(1)


def same_locked(r, ref) -> None:
    assert r.status_code == 404
    assert r.content == ref.content
    assert r.headers["content-security-policy"] == ref.headers["content-security-policy"]
    assert "set-cookie" not in r.headers


# ── Without a device everything is the same locked page ────────────────────

def test_locked_everywhere(app):
    c = fresh(app)
    ref = c.get("/")
    assert ref.status_code == 404 and b"This page is private" in ref.content
    assert ref.headers["cache-control"] == "no-store"
    for method, path in [("GET", "/login"), ("GET", "/invite"), ("GET", "/account"), ("GET", "/admin"),
                         ("GET", "/api/me"), ("GET", "/api/chats"), ("GET", "/no/such/page"), ("GET", "/api/users"),
                         ("POST", "/api/chats"), ("POST", "/api/invites/accept"), ("GET", "/api/enter")]:
        same_locked(c.request(method, path, headers=H), ref)
    same_locked(c.post("/api/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H), ref)
    same_locked(c.post("/api/passkeys/login/options", json={}, headers=H), ref)
    same_locked(c.post("/api/enter", json={"token": "x" * 43}), ref)          # no X-Coder


def test_public_files_and_health(app):
    c = fresh(app)
    assert c.get("/static/css/base.css").status_code == 200
    assert c.get("/static/js/locked.js").status_code == 200
    assert c.get("/manifest.json").status_code == 200
    assert c.get("/apple-touch-icon.png").status_code == 200
    assert c.get("/healthz").json() == {"ok": True}                    # the kubelet: no forwarding headers
    assert c.get("/healthz", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 404


def test_bad_tokens_and_rate_limit(app):
    c = fresh(app)
    ref = c.get("/")
    for t in ["short", "x" * 43, "bad token with spaces and more", 42, None]:
        same_locked(c.post("/api/enter", json={"token": t}, headers=H), ref)
    for _ in range(20):
        c.post("/api/enter", json={"token": "y" * 43}, headers=H)
    # after 20 failures even a good invite is refused for 15 minutes
    inv = app.state.db.create_invite(["chat"])
    same_locked(c.post("/api/enter", json={"token": inv["token"]}, headers=H), ref)
    other_ip = c.post("/api/enter", json={"token": inv["token"]}, headers={**H, "cf-connecting-ip": "5.6.7.8"})
    assert other_ip.status_code == 200


# ── Invites ───────────────────────────────────────────────────────────────

def test_invite_flow(app, tmp_path, monkeypatch, capsys):
    code, out = run_cli(tmp_path, monkeypatch, capsys, "invite-create", "--rights", "chat,evidence", "--note", "mam")
    assert code == 0 and f"{ORIGIN}/invite#" in out
    token = link_token(out)
    c = fresh(app)
    r = c.post("/api/enter", json={"token": token}, headers=H)
    assert r.status_code == 200 and r.json() == {"kind": "invite"}
    assert "dewdrop_device" not in c.cookies
    assert c.get("/invite").status_code == 200                        # the invite cookie opens the invite page...
    assert c.get("/").status_code == 404                               # ...and nothing else
    assert c.get("/api/me").status_code == 404
    r = c.post("/api/invites/accept", json={"token": token, "username": "mam", "password": "long-password-1"}, headers=H)
    assert r.status_code == 201 and r.json()["rights"] == ["chat", "evidence"]
    assert c.cookies.get("dewdrop_device")
    assert c.get("/api/me").json()["username"] == "mam"
    dev = app.state.db.list_devices("mam")
    assert len(dev) == 1 and dev[0]["how"] == "invite"
    # used up: entering again, or accepting again from another browser, fails
    d = fresh(app)
    assert d.post("/api/enter", json={"token": token}, headers=H).status_code == 404
    _, out = run_cli(tmp_path, monkeypatch, capsys, "invite-list")
    assert "used (mam)" in out


def test_invite_cookie_dies_with_the_invite(app):
    inv = app.state.db.create_invite(["chat"])
    c = fresh(app)
    assert c.post("/api/enter", json={"token": inv["token"]}, headers=H).status_code == 200
    app.state.db.delete_invite(inv["id"])
    assert c.get("/invite").status_code == 404


def test_accept_burns_once(app):
    """Two browsers with the same open invite: only one account."""
    inv = app.state.db.create_invite(["chat"])
    a, b = fresh(app), fresh(app)
    for c in (a, b):
        assert c.post("/api/enter", json={"token": inv["token"]}, headers=H).status_code == 200
    r1 = a.post("/api/invites/accept", json={"token": inv["token"], "username": "one", "password": "long-password-1"}, headers=H)
    r2 = b.post("/api/invites/accept", json={"token": inv["token"], "username": "two", "password": "long-password-1"}, headers=H)
    assert r1.status_code == 201
    assert r2.status_code in (400, 404)
    assert app.state.db.get_user("two") is None


# ── Device links ──────────────────────────────────────────────────────────

def test_device_link(app, tmp_path, monkeypatch, capsys):
    code, out = run_cli(tmp_path, monkeypatch, capsys, "device-link", ADMIN[0])
    assert code == 0 and f"{ORIGIN}/#" in out
    token = link_token(out)
    c = fresh(app)
    r = c.post("/api/enter", json={"token": token}, headers=H, )
    assert r.json() == {"kind": "device"} and c.cookies.get("dewdrop_device")
    assert c.get("/login").status_code == 200                          # a device, but still signed out
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H).status_code == 200
    assert c.get("/api/me").status_code == 200
    assert fresh(app).post("/api/enter", json={"token": token}, headers=H).status_code == 404   # one use
    code, _ = run_cli(tmp_path, monkeypatch, capsys, "device-link", "nobody")
    assert code == 1


def test_revoke_device_ends_its_session(app):
    raw = "z" * 43
    dev_id = app.state.db.add_device(ADMIN[0], hashlib.sha256(raw.encode()).hexdigest(), "link")
    c = fresh(app)
    c.cookies.set("dewdrop_device", raw)
    assert c.post("/api/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H).status_code == 200
    assert c.get("/api/me").status_code == 200
    assert app.state.db.revoke_device(dev_id)
    assert c.get("/api/me").status_code == 404                         # the session cannot enrol it again
    assert c.get("/").status_code == 404


# ── The rollout: sessions from before the gate ────────────────────────────

def test_legacy_session_is_enrolled_once(app):
    app.state.db.create_session(ADMIN[0], "old-session-id")            # made before the gate: no device
    c = fresh(app)
    c.cookies.set("coder_session", "old-session-id")
    r = c.get("/api/me")
    assert r.status_code == 200 and "dewdrop_device=" in r.headers["set-cookie"]
    devs = app.state.db.list_devices(ADMIN[0])
    assert len(devs) == 1 and devs[0]["how"] == "session"
    assert c.get("/api/me").status_code == 200
    assert len(app.state.db.list_devices(ADMIN[0])) == 1                # not enrolled again
    # a stolen copy of the old session cookie, without the device, gets nothing now
    thief = fresh(app)
    thief.cookies.set("coder_session", "old-session-id")
    assert thief.get("/api/me").status_code == 404


def test_expired_legacy_session_is_not_enrolled(app):
    db = app.state.db
    id_hash = db.create_session(ADMIN[0], "stale-session-id")
    conn = db._connect()
    conn.execute("UPDATE sessions SET expires = '2020-01-01T00:00:00+00:00' WHERE id_hash = ?", (id_hash,))
    conn.commit()
    c = fresh(app)
    c.cookies.set("coder_session", "stale-session-id")
    assert c.get("/api/me").status_code == 404


# ── Admin lives in the pod ────────────────────────────────────────────────

def test_web_admin_is_gone(app):
    app.state.db.create_session(ADMIN[0], "admin-session")
    c = fresh(app)
    c.cookies.set("coder_session", "admin-session")
    assert c.get("/api/me").status_code == 200
    assert c.get("/admin").status_code == 404
    assert c.get("/api/invites").status_code == 404
    assert c.post("/api/invites", json={"rights": ["chat"]}, headers=H).status_code == 404
    assert c.get("/api/users").status_code == 404
    assert c.delete("/api/users/someone", headers=H).status_code == 404
    assert 'href="/admin"' not in c.get("/").text


def test_cli_users_and_devices(app, tmp_path, monkeypatch, capsys):
    app.state.db.create_invite(["chat"])
    code, out = run_cli(tmp_path, monkeypatch, capsys, "invite-create", "--rights", "root")
    assert code == 2
    _, out = run_cli(tmp_path, monkeypatch, capsys, "user-list")
    assert ADMIN[0] in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "user-delete", ADMIN[0])
    assert code == 2 and app.state.db.get_user(ADMIN[0]) is not None
    app.state.db.add_device(ADMIN[0], "h" * 64, "link", "iPhone · Safari")
    _, out = run_cli(tmp_path, monkeypatch, capsys, "device-list")
    assert "iPhone · Safari" in out
    code, out = run_cli(tmp_path, monkeypatch, capsys, "user-delete", ADMIN[0], "--yes")
    assert code == 0 and app.state.db.get_user(ADMIN[0]) is None and app.state.db.list_devices() == []


def test_gate_off_for_local_development(tmp_path):
    with TestClient(create_app(settings(tmp_path, DEVICE_GATE="0"))) as c:
        assert c.get("/login").status_code == 200
