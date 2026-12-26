"""Where the text of a picture lives: images.db, on the volume without backups, and nowhere in coder.db (chat/ENCRYPTION.md, "Pictures").
Made-up accounts only. Human-owned (security code)."""
from __future__ import annotations

import json
import sqlite3

import pytest

from coder import vault
from coder.db import DB
from test_vault import KEY, SECRET

PART, CRED, BOX = bytes(range(32)), b"passkey", "box"


def make(tmp_path, images=True) -> DB:
    d = DB(str(tmp_path / "data"), KEY, str(tmp_path / "pictures") if images else "")
    d.init_schema()
    return d


def add(d: DB, n: int, user="anna") -> int:
    return d.add_image(user, f"{n:032x}", bytes([n]) * 32, f"{SECRET} {n}", {"seed": n})


def seen(d: DB, user="anna") -> list:
    return [(i["id"], i["prompt"], i["settings"], i["key"], i["file"]) for i in d.list_images(user)]


def row(i: int, n: int) -> tuple:
    return i, f"{SECRET} {n}", {"seed": n}, bytes([n]) * 32, f"{n:032x}"


def main_rows(d: DB) -> int:
    return d._connect().execute("SELECT COUNT(*) FROM main.images").fetchone()[0]


@pytest.fixture()
def unlocked():
    token = vault.UNLOCKED.set({})
    yield lambda **keys: vault.UNLOCKED.set(keys)
    vault.UNLOCKED.reset(token)


def test_a_new_image_leaves_nothing_in_the_main_database(tmp_path):
    d = make(tmp_path)
    d.create_user("anna", "x", ["chat"])
    i = add(d, 1)
    assert seen(d) == [row(i, 1)] and main_rows(d) == 0
    sealed = d._connect().execute("SELECT prompt FROM pics.images").fetchone()[0].encode()
    data = b"".join(p.read_bytes() for p in (tmp_path / "data").iterdir())
    pics = b"".join(p.read_bytes() for p in (tmp_path / "pictures").iterdir())
    assert sealed not in data and b"0" * 31 + b"1" not in data, "the row or its file name is in what gets backed up"
    assert sealed in pics and SECRET.encode() not in pics + data
    assert d.delete_image(i, "anna") == f"{1:032x}" and d.delete_image(i, "anna") is None and seen(d) == []
    assert sealed not in b"".join(p.read_bytes() for p in (tmp_path / "pictures").iterdir()), "deleted, but still in the file or its log"
    assert add(d, 2) > i, "a number is never used twice"


def test_old_rows_move_once_their_owner_looks(tmp_path, unlocked):
    old = make(tmp_path, images=False)
    for u in ("anna", "piet"):
        old.create_user(u, "x", ["chat"])
    a, p, b = add(old, 1), add(old, 2, "piet"), add(old, 3)
    key = old.lock_on("anna", PART, CRED, BOX, BOX)
    old.close()

    d = make(tmp_path)
    assert main_rows(d) == 3 and d.images_today("anna") == 2 and sorted(d.image_files("anna")) == [f"{1:032x}", f"{3:032x}"]
    with pytest.raises(vault.Locked):                                   # the server alone can't move them
        d.list_images("anna")
    assert main_rows(d) == 3
    assert add(d, 4, "piet") > b and seen(d, "piet")[-1] == row(p, 2) and main_rows(d) == 2      # new numbers don't run into rows that wait
    unlocked(anna=key)
    sealed = [r[0].encode() for r in d._connect().execute("SELECT prompt FROM main.images")]
    assert seen(d) == [row(b, 3), row(a, 1)] and main_rows(d) == 0 and d.images_today("anna") == 2
    data = b"".join(f.read_bytes() for f in (tmp_path / "data").iterdir())
    assert len(sealed) == 2 and not any(s in data for s in sealed), "old text is left in the file, a free page or the log"
    assert seen(d) == [row(b, 3), row(a, 1)]


def test_a_row_that_waits_can_be_deleted_while_locked(tmp_path, unlocked):
    old = make(tmp_path, images=False)
    old.create_user("anna", "x", ["chat"])
    i = add(old, 1)
    old.lock_on("anna", PART, CRED, BOX, BOX)
    old.close()
    d = make(tmp_path)
    assert d.delete_image(i, "anna") == f"{1:032x}" and main_rows(d) == 0


@pytest.mark.parametrize("at", ["DELETE FROM main.images", "INSERT OR REPLACE INTO pics.images"])
def test_stopped_halfway_loses_nothing(tmp_path, monkeypatch, at):
    old = make(tmp_path, images=False)
    old.create_user("anna", "x", ["chat"])
    a, b = add(old, 1), add(old, 2)
    old.close()
    d = make(tmp_path)

    class Cut:
        """A connection that breaks at one kind of statement."""
        def __init__(self, conn): self.conn = conn
        def __getattr__(self, name): return getattr(self.conn, name)
        def execute(self, sql, *a): return self._run(self.conn.execute, sql, *a)
        def executemany(self, sql, *a): return self._run(self.conn.executemany, sql, *a)
        def _run(self, f, sql, *a):
            if sql.startswith(at):
                raise RuntimeError("power cut")
            return f(sql, *a)
    real = d._connect()
    monkeypatch.setattr(d, "_connect", lambda: Cut(real))
    with pytest.raises(RuntimeError):
        d.list_images("anna")
    assert main_rows(d) == 2
    monkeypatch.undo()
    assert seen(d) == [row(b, 2), row(a, 1)] and main_rows(d) == 0


def test_the_lock_on_and_off_never_touches_images_db(tmp_path, unlocked):
    d = make(tmp_path)
    d.create_user("anna", "x", ["chat"])
    d.create_user("piet", "x", ["chat"])
    a = add(d, 1)
    raw = lambda: [tuple(r) for r in d._connect().execute("SELECT * FROM pics.images ORDER BY id")]
    tags = lambda u="anna": [r[0] for r in d._connect().execute("SELECT tag FROM image_keys WHERE username = ? ORDER BY id", (u,))]
    before, first = raw(), tags()
    key = d.lock_on("anna", PART, CRED, BOX, BOX)
    assert raw() == before and tags()[0] == first[0] and len(tags()) == 2, "a new key for what comes, the old one for what is there"
    unlocked()
    with pytest.raises(vault.Locked):
        d.list_images("anna")
    unlocked(anna=key)
    b = add(d, 2)
    assert seen(d) == [row(b, 2), row(a, 1)] and raw()[1][3] == tags()[1]
    d.lock_off("anna", PART)
    unlocked()
    assert seen(d) == [row(b, 2), row(a, 1)]
    d.lock_on("piet", PART, CRED, BOX, BOX)
    assert tags("piet") == [], "no key for somebody without images"


def test_rows_can_not_be_read_by_or_moved_to_somebody_else(tmp_path):
    d = make(tmp_path)
    for u in ("anna", "piet"):
        d.create_user(u, "x", ["chat"])
    a, p = add(d, 1), add(d, 2, "piet")
    assert d.get_image(a, "piet") is None and d.delete_image(a, "piet") is None and len(seen(d)) == 1
    conn = d._connect()
    conn.execute("UPDATE pics.images SET username = 'piet' WHERE id = ?", (a,))         # its key belongs to anna: not found for piet
    conn.commit()
    assert [x[0] for x in seen(d, "piet")] == [p]
    tag = conn.execute("SELECT key_tag FROM pics.images WHERE id = ?", (p,)).fetchone()[0]
    conn.execute("UPDATE pics.images SET key_tag = ? WHERE id = ?", (tag, a))
    conn.commit()
    with pytest.raises(vault.VaultError) as e:
        d.list_images("piet")
    assert SECRET not in str(e.value)


def test_a_main_database_from_an_older_backup(tmp_path):
    """Images whose key was not in that backup are left out; the others and new ones work."""
    d = make(tmp_path)
    d.create_user("anna", "x", ["chat"])
    a = add(d, 1)
    conn = d._connect()
    conn.execute("DELETE FROM image_keys")
    conn.commit()
    assert seen(d) == [] and d.get_image(a, "anna") is None
    b = add(d, 2)
    assert seen(d) == [row(b, 2)] and d.vault_status()["images"] == {"encrypted": 6, "readable": 0}


def test_deleting_an_account_takes_its_rows_and_keys(tmp_path):
    d = make(tmp_path)
    for u in ("anna", "piet"):
        d.create_user(u, "x", ["chat"])
        add(d, 1 if u == "anna" else 2, u)
    d.delete_user("anna")
    left = sqlite3.connect(tmp_path / "pictures" / "images.db").execute("SELECT username, settings FROM images").fetchall()
    assert [u for u, _ in left] == ["piet"] and not left[0][1].startswith(json.dumps({})[0]) and len(seen(d, "piet")) == 1
    assert d._connect().execute("SELECT COUNT(*) FROM image_keys").fetchone()[0] == 1
