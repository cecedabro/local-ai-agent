"""The passkey lock (chat/ENCRYPTION.md): stored chats need the server's key and the owner's. Made-up accounts only."""
from __future__ import annotations

import base64
import os

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url

from coder import cli, lock, vault
from coder.app import create_app
from coder.db import DB
from fake_gateway import FakeGateway
from test_vault import KEY, OTHER, SECRET, fill, make, on_disk, view

H = {"X-Coder": "1"}
PART, CRED = bytes(range(100, 132)), b"passkey-of-anna"
BOX = base64.b64encode(os.urandom(60)).decode()


@pytest.fixture(autouse=True)
def nothing_unlocked():
    token = vault.UNLOCKED.set({})
    yield
    vault.UNLOCKED.reset(token)


def locked_db(tmp_path):
    d = make(tmp_path)
    ids, other = fill(d, "anna"), fill(d, "piet")
    before, piet = repr(view(d, "anna", ids)), repr(view(d, "piet", other))
    key = d.lock_on("anna", PART, CRED, BOX, BOX)
    return d, ids, before, key, lambda: repr(view(d, "piet", other)) == piet


def test_stored_chats_need_both_keys(tmp_path):
    d, ids, before, key, piet_same = locked_db(tmp_path)
    with pytest.raises(vault.Locked):                                  # VAULT_KEY alone: an admin
        view(d, "anna", ids)
    for call in (lambda: d.add_message(ids["chat"], "user", "x"), lambda: d.create_chat("anna"), lambda: d.create_folder("anna", "x"),
                 lambda: d.require_open("anna")):
        with pytest.raises(vault.Locked):
            call()
    assert piet_same()
    vault.UNLOCKED.set({"anna": key})
    assert repr(view(d, "anna", ids)) == before                        # both: everything is back, unchanged
    vault.UNLOCKED.set({"anna": vault.two_part_key(bytes(32), PART)})    # the passkey's part without the server's
    with pytest.raises(vault.Locked):
        view(d, "anna", ids)
    vault.UNLOCKED.set({"piet": key})                                  # someone else's session
    with pytest.raises(vault.Locked):
        view(d, "anna", ids)
    assert d.lock_open("anna", PART) == key
    for wrong in (bytes(32), PART[::-1]):
        with pytest.raises(vault.VaultError):
            d.lock_open("anna", wrong)
    files = on_disk(tmp_path)
    assert SECRET.encode() not in files and PART not in files and key not in files
    with pytest.raises(vault.VaultError):
        DB(str(tmp_path), OTHER).init_schema()


def test_the_old_key_is_worthless_after_locking(tmp_path):
    d = make(tmp_path)
    ids = fill(d, "anna")
    conn = d._connect()
    old = d._key(conn, "anna")
    d.lock_on("anna", PART, CRED, BOX, BOX)
    value = conn.execute("SELECT content FROM messages WHERE id = ?", (ids["q"],)).fetchone()[0]
    with pytest.raises(vault.VaultError):
        vault.unseal(old, "anna", f"chat:{ids['chat']}", "messages.content", ids["q"], value)


def test_off_again_and_a_key_from_before_never_writes(tmp_path):
    d, ids, before, key, piet_same = locked_db(tmp_path)
    with pytest.raises(vault.VaultError):
        d.lock_off("anna", bytes(32))
    d.lock_off("anna", PART)
    assert repr(view(d, "anna", ids)) == before and piet_same() and not d.lock_info("anna")["locks"]
    d.lock_on("anna", PART, CRED, BOX, BOX)
    vault.UNLOCKED.set({"anna": key})                                  # the same device part, but an older server part
    with pytest.raises(vault.Locked):
        d.add_message(ids["chat"], "user", "x")


def test_a_failure_halfway_changes_nothing(tmp_path, monkeypatch):
    d = make(tmp_path)
    ids = fill(d, "anna")
    before, real, n = repr(view(d, "anna", ids)), vault.seal, []

    def breaks(*a):
        n.append(1)
        if len(n) > 8:
            raise RuntimeError("power cut")
        return real(*a)
    monkeypatch.setattr(vault, "seal", breaks)
    with pytest.raises(RuntimeError):
        d.lock_on("anna", PART, CRED, BOX, BOX)
    monkeypatch.undo()
    assert repr(view(d, "anna", ids)) == before and not d.lock_info("anna")["on"]


def test_cli_and_deleting_a_locked_account(tmp_path, monkeypatch, capsys):
    d, *_ = locked_db(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_KEY", KEY)
    assert cli.main(["vault-status"]) == 0 and "1 account(s) locked" in capsys.readouterr().out
    assert cli.main(["vault-encrypt", "--yes"]) == 0
    assert cli.main(["vault-decrypt", "--yes"]) == 1 and "locked with a passkey" in capsys.readouterr().err
    d.delete_user("anna")
    assert not d.lock_info("anna")["locks"] and d._connect().execute("SELECT COUNT(*) FROM locks").fetchone()[0] == 0


def test_idle_sessions_are_locked():
    now = [0.0]
    k = lock.Keys(lambda: now[0])
    k.put("s1", "anna", b"k"), k.put("s2", "anna", b"k")
    now[0] = lock.IDLE - 1
    assert k.get("s1", use=True) == {"anna": b"k"} and k.get("s2", use=False) == {"anna": b"k"}     # looking is not use
    now[0] = lock.IDLE + 1
    assert k.get("s1", use=True) and k.get("s2", use=True) == {} and "s2" not in k._open
    k.drop("anna")
    assert not k._open


# ---------------------------------------------------------------- over HTTP
def parcel(server_key: str, username: str, part: bytes) -> str:
    """What lock.js sends."""
    mine = ec.generate_private_key(ec.SECP256R1())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(server_key)))
    box = vault._seal(vault._derive(shared, "device part to server"), part, vault._aad("device part", username))
    return base64.b64encode(mine.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint) + box).decode()


@pytest.fixture()
def world(tmp_path):
    gw = FakeGateway().start()
    app = create_app({"DATA_DIR": str(tmp_path), "GATEWAY_URL": gw.url + "/v1", "GATEWAY_KEY": "k", "STATUS_URL": gw.url, "ADMIN_USER": "anna",
                      "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0", "DEVICE_GATE": "0", "VAULT_KEY": KEY})
    with TestClient(app):
        app.state.db.add_passkey("anna", CRED, b"pk", 0, "iPhone")
        yield app, gw
    gw.stop()


def sign_in(app) -> TestClient:
    c = TestClient(app, headers=H)
    assert c.post("/api/login", json={"username": "anna", "password": "admin-password-123"}).status_code == 200
    return c


def do(c, action, part=PART, **body):
    return c.post(f"/api/lock/{action}", json={"main": parcel(c.get("/api/lock").json()["server_key"], "anna", part), **body})


def switch_on(c):
    return do(c, "on", credential=bytes_to_base64url(CRED), box=BOX, recovery=BOX)


def test_each_session_unlocks_for_itself(world):
    app, gw = world
    a, b = sign_in(app), sign_in(app)
    cid = a.post("/api/chats", json={}).json()["id"]
    a.post(f"/api/chats/{cid}/messages", json={"content": "a made-up message"})
    f = app.state.db.add_file("anna", "a.txt", 1, b"x", text="x")
    assert switch_on(a).status_code == 200
    assert a.get(f"/api/chats/{cid}").json()["messages"][0]["content"] == "a made-up message"
    asked = len(gw.chat_requests())
    assert b.get("/", follow_redirects=False).headers["location"] == b.get("/profiles", follow_redirects=False).headers["location"] == "/unlock"
    for r in (b.get(f"/api/files/{f}"), b.get("/api/chats"), b.get(f"/api/chats/{cid}"), b.get(f"/api/chats/{cid}/live"), b.get("/api/profiles/general"),
              b.post(f"/api/chats/{cid}/messages", json={"content": "x"}), b.post("/api/chats", json={}), b.post(f"/api/chats/{cid}/compress")):
        assert (r.status_code, r.json()) == (423, {"error": "locked"})
    assert len(gw.chat_requests()) == asked, "the model saw nothing"
    i = b.get("/api/lock").json()
    assert (i["on"], i["unlocked"], [x["kind"] for x in i["locks"]], i["locks"][0]["name"]) == (True, False, ["passkey", "recovery"], "iPhone")
    assert do(b, "open", bytes(32)).status_code == 400 and b.get("/api/chats").status_code == 423
    assert do(b, "open").status_code == 200 and len(b.get("/api/chats").json()) == 1
    r = b.post(f"/api/chats/{cid}/messages", json={"content": "one more"})
    assert "event: done" in r.text and len(b.get(f"/api/chats/{cid}").json()["messages"]) == 4
    b.post("/api/logout")
    assert not app.state.keys._open, "signing out takes the keys out of memory"


def test_what_is_refused(world):
    app, _ = world
    c = sign_in(app)
    assert TestClient(app, headers=H).get("/api/lock").status_code == 401
    assert do(c, "on", credential=bytes_to_base64url(b"someone else's"), box=BOX, recovery=BOX).status_code == 400
    assert do(c, "on", credential=bytes_to_base64url(CRED), box="short", recovery=BOX).status_code == 400
    assert do(c, "on", credential=bytes_to_base64url(CRED), box=BOX).status_code == 400
    assert do(c, "open").status_code == 400 and do(c, "nonsense").status_code == 404
    assert c.post("/api/lock/open", json={"main": "x"}).status_code == 400
    assert not c.get("/api/lock").json()["on"]
    assert switch_on(c).status_code == 200 and switch_on(c).status_code == 400
    p = c.get("/api/passkeys").json()[0]["id"]
    assert c.delete(f"/api/passkeys/{p}").status_code == 409, "the only passkey that opens the chats"
    app.state.db.add_passkey("anna", b"second", b"pk", 0, "Mac")
    assert do(c, "add", credential=bytes_to_base64url(b"second"), box=BOX).status_code == 200
    assert c.delete(f"/api/passkeys/{p}").status_code == 204
    new = base64.b64encode(os.urandom(60)).decode()
    assert do(c, "add", box=new).status_code == 200
    assert [(x["kind"], x["name"]) for x in c.get("/api/lock").json()["locks"]] == [("passkey", "Mac"), ("recovery", "")]
    assert do(c, "off").status_code == 200 and c.get("/api/chats").status_code == 200 and not app.state.keys._open


def test_a_password_change_locks_the_other_sessions(world):
    app, _ = world
    a, b = sign_in(app), sign_in(app)
    switch_on(a), do(b, "open")
    assert len(app.state.keys._open) == 2
    assert a.post("/api/me/password", json={"current": "admin-password-123", "new": "another-password-1"}).status_code == 200
    assert len(app.state.keys._open) == 1 and a.get("/api/chats").status_code == 200


def test_without_a_vault_key_there_is_no_lock(tmp_path):
    app = create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "anna", "ADMIN_PASSWORD": "admin-password-123", "SECURE_COOKIES": "0",
                      "DEVICE_GATE": "0", "VAULT_KEY": ""})
    with TestClient(app):
        app.state.db.add_passkey("anna", CRED, b"pk", 0, "iPhone")
        c = sign_in(app)
        assert not c.get("/api/lock").json()["available"] and switch_on(c).status_code == 400 and c.get("/api/chats").status_code == 200
