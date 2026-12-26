"""Encryption at rest (chat/ENCRYPTION.md): made-up accounts and made-up secrets only. Human-owned."""
import base64
import hashlib
import threading

import pytest

from coder import cli, vault
from coder.db import DB, SEALED

KEY = base64.b64encode(bytes(range(32))).decode()
OTHER = base64.b64encode(bytes(32)).decode()
SECRET = "zeepaardje-geheim"          # a word that must never be found in the files


def fill(d: DB, user: str) -> dict:
    """One of everything a person can write."""
    if d.get_user(user) is None:
        d.create_user(user, "x", ["chat"])
    chat = d.create_chat(user)["id"]
    d.update_chat_title(chat, user, f"{SECRET} title {user}")
    q = d.add_message(chat, "user", f"{SECRET} vraag é 🌊")
    a = d.add_message(chat, "assistant", f"{SECRET} answer", sources=[{"title": SECRET}], trail=[{"query": SECRET}],
                      verify={"note": SECRET}, thinking=f"{SECRET} thought")
    d.add_message_at(chat, "summary", f"{SECRET} summary", "2026-01-01T00:00:00+00:00")
    f = d.add_file(user, f"{SECRET}.md", 9, f"\x00\xff{SECRET}".encode("latin-1"), text=f"{SECRET} text")
    d.add_message_files(q, [f])
    folder = d.create_folder(user, f"{SECRET} folder")["id"]
    d.set_profile_settings(user, "uncensored", instructions=f"{SECRET} instructions", web=False)
    src = d.add_source(user, "general", "doc", f"{SECRET} doc", domain=f"{SECRET}.nl", note=SECRET, filters={"x": SECRET}, content=SECRET)["id"]
    d.add_browser_site(user, "home", f"{SECRET}.example")
    d.set_browser_state(user, "home", {"cookies": [{"name": "x", "value": SECRET}]})
    d.add_image(user, "0" * 32, SECRET.encode(), f"{SECRET} bread", {"style": SECRET})
    return {"chat": chat, "q": q, "a": a, "file": f, "folder": folder, "src": src}


def view(d: DB, user: str, i: dict) -> list:
    """Everything the app can read back."""
    return [d.get_chat(i["chat"], user), d.list_chats(user), d.get_messages(i["chat"], user), d.get_messages_for_completion(i["chat"]),
            d.get_message(i["a"], user), d.get_file(i["file"], user), d.get_file(i["file"]), d.get_file_content(i["file"]),
            d.get_file_text(i["file"]), d.list_folders(user), d.get_folder(i["folder"], user), d.get_profile_settings(user, "uncensored"),
            d.list_sources(user, "general"), d.get_source(i["src"], user),
            d.browser_sites(user, "home"), d.browser_state(user, "home"), d.list_images(user)]


def on_disk(tmp_path) -> bytes:
    return b"".join(p.read_bytes() for p in tmp_path.iterdir() if p.is_file())


def make(tmp_path, key=KEY) -> DB:
    d = DB(str(tmp_path), key)
    d.init_schema()
    return d


def test_nothing_readable_on_disk_and_everything_reads_back(tmp_path):
    d = make(tmp_path)
    ids = fill(d, "anna")
    assert SECRET.encode() not in on_disk(tmp_path)
    m = d.get_messages(ids["chat"], "anna")
    assert m[1]["content"] == f"{SECRET} vraag é 🌊" and m[1]["files"][0]["name"] == f"{SECRET}.md"
    assert (m[2]["sources"], m[2]["trail"], m[2]["verify"], m[2]["thinking"]) == (
        [{"title": SECRET}], [{"query": SECRET}], {"note": SECRET}, f"{SECRET} thought")
    assert d.get_file_content(ids["file"]) == f"\x00\xff{SECRET}".encode("latin-1")
    assert d.rename_folder(ids["folder"], "anna", "b") and d.update_source(ids["src"], "anna", note="n", filters={"y": 1}, enabled=False)
    s = d.get_source(ids["src"], "anna")
    assert (s["note"], s["filters"], s["enabled"], s["title"]) == ("n", {"y": 1}, False, f"{SECRET} doc")
    assert not d.update_source(ids["src"], "piet", note="n") and not d.update_source(ids["src"], "anna", nope=1)
    assert all(n["readable"] == 0 and (n["encrypted"] > 0 or t == "image_keys") for t, n in d.vault_status().items())     # those: test_image_rows.py


def test_the_same_as_without_encryption(tmp_path):
    """The app sees exactly the same rows, whether encryption is on or off."""
    views = []
    for name, key in (("off", ""), ("on", KEY)):
        d = make(tmp_path / name, key)
        ids = fill(d, "anna")
        d.create_folder("anna", "alpha"), d.create_folder("anna", "Beta")
        views.append(repr([_no_times(v) for v in view(d, "anna", ids)]))
    assert views[0] == views[1]


def _no_times(v):
    if isinstance(v, list):
        return [_no_times(x) for x in v]
    return {k: _no_times(x) for k, x in v.items() if k not in ("created", "updated")} if isinstance(v, dict) else v


def test_encrypting_an_existing_database_and_undoing_it(tmp_path):
    d = make(tmp_path, "")
    ids = {u: fill(d, u) for u in ("anna", "piet")}
    odd = d.add_message(ids["anna"]["chat"], "user", "dv1:typed by hand")       # looks encrypted, is not
    before = {u: view(d, u, ids[u]) for u in ids}
    d.close()
    assert SECRET.encode() in on_disk(tmp_path)

    d = make(tmp_path)
    d.update_chat_title(ids["piet"]["chat"], "piet", f"{SECRET} title piet")     # mixed: this one is already encrypted
    n = d.vault_convert(True)
    assert n > 20 and d.vault_convert(True) == 0                                 # a second run changes nothing
    after = {u: view(d, u, ids[u]) for u in ids}
    assert repr(_no_times(after["anna"])) == repr(_no_times(before["anna"])) and d.get_message(odd, "anna")["content"] == "dv1:typed by hand"
    assert all(x["readable"] == 0 for x in d.vault_status().values())
    assert SECRET.encode() not in on_disk(tmp_path), "old text is left in the file, a free page or the log"

    d.vault_convert(False)
    assert all(x["encrypted"] <= 1 for x in d.vault_status().values())           # 1: the hand-typed one
    d.close()
    assert repr(_no_times(view(make(tmp_path, ""), "anna", ids["anna"]))) == repr(_no_times(before["anna"]))


def test_a_failure_halfway_changes_nothing(tmp_path, monkeypatch):
    d = make(tmp_path, "")
    ids = fill(d, "anna")
    d.close()
    d = make(tmp_path)
    before, real, calls = d.vault_status(), vault.seal, []

    def breaks(*a):
        calls.append(1)
        if len(calls) == 9:
            raise RuntimeError("power cut")
        return real(*a)
    monkeypatch.setattr(vault, "seal", breaks)
    with pytest.raises(RuntimeError):
        d.vault_convert(True)
    assert d.vault_status() == before and d.get_chat(ids["chat"], "anna")["title"] == f"{SECRET} title anna"
    calls[:] = [1] * 8                                                            # and a message that can't be encrypted
    n = len(d.get_messages(ids["chat"], "anna"))
    with pytest.raises(RuntimeError):
        d.add_message(ids["chat"], "user", "x")
    assert len(d.get_messages(ids["chat"], "anna")) == n


def test_wrong_or_missing_key_refuses_to_start(tmp_path):
    fill(make(tmp_path), "anna")
    with pytest.raises(vault.VaultError, match="set VAULT_KEY"):
        make(tmp_path, "")
    with pytest.raises(vault.VaultError, match="not the key"):
        make(tmp_path, OTHER)
    for bad in ("abc", "é", base64.b64encode(b"short").decode()):
        with pytest.raises(vault.VaultError, match="32 random bytes"):
            DB(str(tmp_path), bad)


def test_values_cannot_be_moved_or_changed(tmp_path):
    d = make(tmp_path)
    a, b = fill(d, "anna"), fill(d, "piet")
    conn = d._connect()
    raw = lambda i: conn.execute("SELECT content FROM messages WHERE id = ?", (i,)).fetchone()[0]
    for value in (raw(a["q"]), raw(a["a"]), raw(b["a"])[:-8] + "AAAAAAA=", "dv1:%%%"):    # other user, changed, damaged
        conn.execute("UPDATE messages SET content = ? WHERE id = ?", (value, b["a"]))
        conn.commit()
        with pytest.raises(vault.VaultError) as e:
            d.get_messages(b["chat"], "piet")
        assert SECRET not in str(e.value)


def test_every_account_has_its_own_key(tmp_path):
    d = make(tmp_path)
    d.create_user("anna", "x", ["chat"])
    d.seed_admin("nobody", "x")                                                   # not the first user: no account, no key
    inv = d.create_invite(["chat"])
    assert d.accept_invite(hashlib.sha256(inv["token"].encode()).hexdigest(), "piet", "x") == ["chat"]
    conn = d._connect()
    assert {r["username"] for r in conn.execute("SELECT username FROM account_keys")} == {"anna", "piet"}
    assert d._key(conn, "anna") != d._key(conn, "piet")
    old = d._key(conn, "piet")
    d.delete_user("piet")
    d.create_user("piet", "x", ["chat"])                                          # the same name later: a new key
    assert d._key(conn, "piet") != old


def test_two_threads_write_at_once(tmp_path):
    d = make(tmp_path)
    d.create_user("anna", "x", ["chat"])
    chats = [d.create_chat("anna")["id"] for _ in range(4)]
    ts = [threading.Thread(target=lambda c=c: [d.add_message(c, "user", f"{c}-{i}") for i in range(25)]) for c in chats]
    [t.start() for t in ts], [t.join() for t in ts]
    for c in chats:
        assert [m["content"] for m in d.get_messages(c, "anna")] == [f"{c}-{i}" for i in range(25)]


def test_all_text_columns_are_covered(tmp_path):
    """A new text column must be encrypted, or be named here as readable on purpose."""
    readable = {"chats": {"username", "profile", "created", "updated"}, "messages": {"role", "created"},
                "files": {"username", "created", "kind"}, "folders": {"username", "created"},
                "profile_settings": {"username", "profile"}, "sources": {"username", "profile", "kind", "created"},
                "browser_sites": {"username", "way", "created"}, "browser_logins": {"username", "way", "created"},
                "images": {"username", "file", "created"}, "image_keys": {"username", "tag", "created"}}
    conn = make(tmp_path)._connect()
    for table, _, cols in SEALED:
        text = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})") if r["type"] in ("TEXT", "BLOB")}
        assert text == set(cols) | readable[table], table


def test_cli(tmp_path, monkeypatch, capsys):
    ids = fill(make(tmp_path, ""), "anna")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("VAULT_KEY", raising=False)
    assert cli.main(["vault-encrypt", "--yes"]) == 1 and "set VAULT_KEY first" in capsys.readouterr().err
    monkeypatch.setenv("VAULT_KEY", KEY)
    assert cli.main(["vault-encrypt"]) == 2 and cli.main(["vault-encrypt", "--yes"]) == 0
    assert cli.main(["vault-status"]) == 0
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err and KEY not in out.out + out.err
    assert make(tmp_path).get_chat(ids["chat"], "anna")["title"].startswith(SECRET)
    monkeypatch.setenv("VAULT_KEY", OTHER)
    assert cli.main(["vault-status"]) == 1 and "not the key" in capsys.readouterr().err


def test_the_format_stays_the_same():
    """A value made by the first version must open forever."""
    k = bytes(range(32))
    fixed = vault.PREFIX + base64.b64encode(bytes(12) + vault.AESGCM(vault._derive(k, "chat:7")).encrypt(
        bytes(12), b"hoi", b'["dewdrop/v1","anna","chat:7","messages.content","3"]')).decode()
    assert fixed == "dv1:AAAAAAAAAAAAAAAAAFPYZW8lgZRVQ+tJFImv1zu4UQ=="
    assert vault.unseal(k, "anna", "chat:7", "messages.content", 3, fixed) == "hoi"
