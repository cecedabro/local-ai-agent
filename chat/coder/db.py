"""Database setup for the coder chat app (SPEC §0, §1).

sqlite3, WAL mode, foreign_keys=ON, threading.Lock.  All tables from T01 details.
Times are ISO-8601 UTC strings.
"""
from __future__ import annotations

import base64
import json
import os
import time

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import vault
from .auth import hash_password


_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username    TEXT PRIMARY KEY,
    pw_hash     TEXT NOT NULL,
    rights      TEXT NOT NULL DEFAULT 'chat',
    theme       TEXT NOT NULL DEFAULT 'auto',
    icon        TEXT NOT NULL DEFAULT '',
    created     TEXT NOT NULL,
    last_login  TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id_hash   TEXT PRIMARY KEY,
    username  TEXT NOT NULL REFERENCES users(username),
    created   TEXT NOT NULL,
    expires   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invites (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    rights     TEXT NOT NULL,
    note       TEXT,
    created    TEXT NOT NULL,
    expires    TEXT NOT NULL,
    used_by    TEXT,
    deleted    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chats (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    username              TEXT NOT NULL REFERENCES users(username),
    title                 TEXT NOT NULL DEFAULT 'New chat',
    profile               TEXT NOT NULL DEFAULT 'general',
    created               TEXT NOT NULL,
    updated               TEXT NOT NULL,
    last_prompt_tokens    INTEGER DEFAULT NULL,
    last_completion_tokens INTEGER DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role    TEXT NOT NULL,
    content TEXT NOT NULL,
    created TEXT NOT NULL,
    tokens  INTEGER DEFAULT NULL,
    tps     REAL DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS files (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    name     TEXT NOT NULL,
    size     INTEGER NOT NULL,
    content  BLOB NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_files (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    file_id    INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    PRIMARY KEY (message_id, file_id)
);

CREATE TABLE IF NOT EXISTS login_failures (
    key  TEXT NOT NULL,
    at   TEXT NOT NULL,
    PRIMARY KEY (key, at)
);

CREATE TABLE IF NOT EXISTS passkeys (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL REFERENCES users(username),
    credential_id BLOB NOT NULL UNIQUE,
    public_key    BLOB NOT NULL,
    sign_count    INTEGER NOT NULL DEFAULT 0,
    name          TEXT NOT NULL,
    created       TEXT NOT NULL,
    last_used     TEXT
);

CREATE TABLE IF NOT EXISTS webauthn_challenges (
    key_hash  TEXT PRIMARY KEY,
    kind      TEXT NOT NULL,
    username  TEXT,
    challenge BLOB NOT NULL,
    expires   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    name     TEXT NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_settings (
    username     TEXT NOT NULL REFERENCES users(username),
    profile      TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '',
    web          INTEGER NOT NULL DEFAULT 1,
    seeded       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (username, profile)
);

CREATE TABLE IF NOT EXISTS devices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL REFERENCES users(username),
    token_hash TEXT NOT NULL UNIQUE,
    label      TEXT NOT NULL DEFAULT '',
    how        TEXT NOT NULL,
    created    TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    revoked    TEXT
);

CREATE TABLE IF NOT EXISTS device_links (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    username   TEXT NOT NULL REFERENCES users(username),
    token_hash TEXT NOT NULL UNIQUE,
    created    TEXT NOT NULL,
    expires    TEXT NOT NULL,
    used       TEXT,
    revoked    TEXT
);

CREATE TABLE IF NOT EXISTS sources (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    profile  TEXT NOT NULL,
    kind     TEXT NOT NULL,
    title    TEXT NOT NULL,
    domain   TEXT NOT NULL DEFAULT '',
    note     TEXT NOT NULL DEFAULT '',
    filters  TEXT NOT NULL DEFAULT '{}',
    content  TEXT NOT NULL DEFAULT '',
    enabled  INTEGER NOT NULL DEFAULT 1,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_keys (
    username TEXT PRIMARY KEY REFERENCES users(username),
    holder   TEXT NOT NULL DEFAULT 'server',
    wrapped  BLOB NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS locks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL REFERENCES users(username),
    kind          TEXT NOT NULL,
    credential_id BLOB,
    box           TEXT NOT NULL,
    created       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_sites (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    way      TEXT NOT NULL,
    site     TEXT NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS browser_any (
    username TEXT NOT NULL REFERENCES users(username),
    way      TEXT NOT NULL,
    PRIMARY KEY (username, way)
);

CREATE TABLE IF NOT EXISTS browser_logins (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    way      TEXT NOT NULL,
    state    TEXT NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    file     TEXT NOT NULL,
    prompt   TEXT NOT NULL,
    settings TEXT NOT NULL,
    key      TEXT NOT NULL,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS image_keys (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL REFERENCES users(username),
    tag      TEXT NOT NULL UNIQUE,
    key      TEXT NOT NULL,
    created  TEXT NOT NULL
);
"""

# images.db, next to the pictures, on the volume without backups: a deleted text is then in no backup either. The table `images` above is the
# old place; its rows move here when their owner has the account open (_move_images). key_tag: which of image_keys encrypts the row.
_PICS = """
CREATE TABLE IF NOT EXISTS pics.images (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    file     TEXT NOT NULL,
    key_tag  TEXT NOT NULL,
    prompt   TEXT NOT NULL,
    settings TEXT NOT NULL,
    key      TEXT NOT NULL,
    created  TEXT NOT NULL
);
"""

# What people write, per table: (table, id column, encrypted columns). Everything else stays readable (ENCRYPTION.md).
SEALED = (
    ("chats", "id", ("title",)),
    ("messages", "id", ("content", "sources", "trail", "verify", "thinking", "drawn")),
    ("files", "id", ("name", "content", "text")),
    ("folders", "id", ("name",)),
    ("profile_settings", "profile", ("instructions",)),
    ("sources", "id", ("title", "domain", "note", "filters", "content")),
    ("browser_sites", "id", ("site",)),
    ("browser_logins", "id", ("state",)),
    ("images", "id", ("prompt", "settings", "key")),       # the pictures are files, each with its own key (imagegen/studio/store.py)
    ("image_keys", "id", ("key",)),                        # what encrypts the rows of images.db, so a new account key never has to touch that file
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DB:
    def __init__(self, data_dir: str, vault_key: str = "", images_dir: str = "") -> None:
        self._vault = vault.Vault(vault_key) if vault_key else None     # None: nothing is encrypted
        self._lock = threading.RLock()
        self._path = Path(data_dir)
        self._path.mkdir(parents=True, exist_ok=True)
        self._db_path = self._path / "coder.db"
        self._pics = Path(images_dir) / "images.db" if images_dir and vault_key else None      # None: images stay in coder.db
        self._local = threading.local()

    def _connect(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self._db_path.as_uri(),
                uri=True,
                timeout=30,
                check_same_thread=False,
            )
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA secure_delete=ON")       # deleted text is overwritten, not only unlinked
            if self._pics:
                self._pics.parent.mkdir(parents=True, exist_ok=True)
                conn.execute("ATTACH DATABASE ? AS pics", (str(self._pics),))
                conn.execute("PRAGMA pics.journal_mode=WAL")
                conn.execute("PRAGMA pics.secure_delete=ON")
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    def init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            conn.executescript(_SCHEMA)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(chats)")}
            if "folder_id" not in cols:
                conn.execute("ALTER TABLE chats ADD COLUMN folder_id INTEGER DEFAULT NULL")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "stopped" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN stopped INTEGER NOT NULL DEFAULT 0")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "sources" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "trail" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN trail TEXT NOT NULL DEFAULT '[]'")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "verify" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN verify TEXT DEFAULT NULL")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "thinking" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN thinking TEXT NOT NULL DEFAULT ''")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
            if "thought_s" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN thought_s REAL DEFAULT NULL")
            if "drawn" not in cols:
                conn.execute("ALTER TABLE messages ADD COLUMN drawn TEXT DEFAULT NULL")      # ids of pictures made in the answer (SPEC §26)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
            if "icon" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN icon TEXT NOT NULL DEFAULT ''")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(files)")}
            if "kind" not in cols:
                conn.execute("ALTER TABLE files ADD COLUMN kind TEXT NOT NULL DEFAULT 'text'")
            if "text" not in cols:
                conn.execute("ALTER TABLE files ADD COLUMN text TEXT DEFAULT NULL")
            if "made" not in cols:
                conn.execute("ALTER TABLE files ADD COLUMN made INTEGER NOT NULL DEFAULT 0")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
            if "device_id" not in cols:      # SPEC §18: NULL = a session from before the gate
                conn.execute("ALTER TABLE sessions ADD COLUMN device_id INTEGER DEFAULT NULL")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(account_keys)")}
            if "proof" not in cols:          # set while holder = 'device': shows that an account key is the right one
                conn.execute("ALTER TABLE account_keys ADD COLUMN proof BLOB DEFAULT NULL")
            self._check_keys(conn)
            if self._pics:
                conn.executescript(_PICS)
                # numbers go on where the old table stopped, so a row that still has to move keeps its own
                old, new = (conn.execute(f"SELECT COALESCE(MAX(seq), 0) FROM {db}.sqlite_sequence WHERE name = 'images'").fetchone()[0] for db in ("main", "pics"))
                if old > new:
                    conn.execute("DELETE FROM pics.sqlite_sequence WHERE name = 'images'")
                    conn.execute("INSERT INTO pics.sqlite_sequence (name, seq) VALUES ('images', ?)", (old,))
            conn.commit()

    # ── Encryption (chat/ENCRYPTION.md) ──────────────────────────────────
    def _check_keys(self, conn: sqlite3.Connection) -> None:
        """At start: every account has a key and VAULT_KEY opens it. Refuse to run otherwise, before anything is written."""
        rows = conn.execute("SELECT username, wrapped FROM account_keys").fetchall()
        if self._vault is None:
            if rows:
                raise vault.VaultError("this database is encrypted: set VAULT_KEY")
            return
        for r in rows:
            try:
                self._vault.unwrap(r["username"], r["wrapped"])
            except vault.VaultError:
                raise vault.VaultError("VAULT_KEY is not the key this database was encrypted with") from None
        for r in conn.execute("SELECT username FROM users WHERE username NOT IN (SELECT username FROM account_keys)").fetchall():
            self._make_key(conn, r["username"])

    def _make_key(self, conn: sqlite3.Connection, username: str) -> None:
        """A new account gets its own key, in the same transaction as the account itself."""
        if self._vault is not None:
            conn.execute("INSERT INTO account_keys (username, wrapped, created) VALUES (?, ?, ?)",
                         (username, self._vault.new_wrapped_key(username), _now_iso()))

    def _key(self, conn: sqlite3.Connection, username: str) -> bytes:
        # read every time, never kept: another process may have deleted the account and made it again
        row = conn.execute("SELECT holder, wrapped, proof FROM account_keys WHERE username = ?", (username,)).fetchone()
        if row is None or self._vault is None:
            raise vault.VaultError("this account has no key")
        if row["holder"] == "device":
            key = vault.UNLOCKED.get().get(username)
            if key is None or not vault.proves(key, username, row["proof"]):      # a key from before a change never writes
                raise vault.Locked("this account is locked")
            return key
        return self._vault.unwrap(username, row["wrapped"])

    # ── The passkey lock (chat/ENCRYPTION.md) ────────────────────────────
    def lock_info(self, username: str) -> dict[str, Any]:
        """{"available", "on", "locks": [{"kind", "credential_id", "box"}]}. A box is the device part, encrypted in the browser."""
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT holder FROM account_keys WHERE username = ?", (username,)).fetchone()
            locks = conn.execute("SELECT kind, credential_id, box FROM locks WHERE username = ? ORDER BY id", (username,)).fetchall()
            return {"available": self._vault is not None and row is not None, "on": row is not None and row["holder"] == "device",
                    "locks": [dict(r) for r in locks]}

    def require_open(self, username: str) -> None:
        """Raises vault.Locked when this request may not read the account's chats."""
        if self._vault is not None:
            with self._lock:
                self._key(self._connect(), username)

    def lock_open(self, username: str, device_part: bytes) -> bytes:
        """The account key, when the device part is the right one."""
        with self._lock:
            row = self._connect().execute("SELECT holder, wrapped, proof FROM account_keys WHERE username = ?", (username,)).fetchone()
        if self._vault is None or row is None or row["holder"] != "device":
            raise vault.VaultError("this account has no passkey lock")
        key = vault.two_part_key(self._vault.unwrap(username, row["wrapped"]), device_part)
        if not vault.proves(key, username, row["proof"]):
            raise vault.VaultError("this key does not open the account")
        return key

    def lock_on(self, username: str, device_part: bytes, credential_id: bytes, box: str, recovery: str) -> bytes:
        """Give the account a new two-part key and encrypt everything again with it. Returns that key."""
        if self._vault is None or self.lock_info(username)["on"]:
            raise vault.VaultError("the passkey lock can't be switched on")
        wrapped = self._vault.new_wrapped_key(username)            # a new server part: old backups can hold the old one
        key = vault.two_part_key(self._vault.unwrap(username, wrapped), device_part)
        self._change_key(username, key, wrapped, "device", vault.new_proof(key, username),
                         [("passkey", credential_id, box), ("recovery", None, recovery)])
        return key

    def lock_off(self, username: str, device_part: bytes) -> None:
        """Back to a key that the server holds on its own."""
        key = self.lock_open(username, device_part)
        wrapped = self._vault.new_wrapped_key(username)
        token = vault.UNLOCKED.set({username: key})
        try:
            self._change_key(username, self._vault.unwrap(username, wrapped), wrapped, "server", None, [])
        finally:
            vault.UNLOCKED.reset(token)

    def lock_add(self, username: str, kind: str, credential_id: bytes | None, box: str) -> None:
        """One more passkey that opens the account, or a new recovery code in place of the old one."""
        with self._lock:
            conn = self._connect()
            if kind == "recovery":
                conn.execute("DELETE FROM locks WHERE username = ? AND kind = 'recovery'", (username,))
            conn.execute("INSERT INTO locks (username, kind, credential_id, box, created) VALUES (?, ?, ?, ?, ?)",
                         (username, kind, credential_id, box, _now_iso()))
            conn.commit()

    def _change_key(self, username: str, new: bytes, wrapped: bytes, holder: str, proof: bytes | None, locks: list[tuple]) -> None:
        """Everything of this account from its old key to `new`, in one transaction: all or nothing."""
        with self._lock:
            conn = self._connect()
            self._move_images(conn, username)
            conn.execute("BEGIN IMMEDIATE")
            try:
                old = self._key(conn, username)
                for table, id_col, cols in SEALED:
                    msg = table == "messages"
                    rows = conn.execute(f"SELECT t.{id_col} AS row, {'t.chat_id' if msg else 'NULL'} AS chat_id FROM {table} t "
                                        + ("JOIN chats c ON c.id = t.chat_id WHERE c.username = ?" if msg else "WHERE t.username = ?"),
                                        (username,)).fetchall()
                    for r in rows:
                        row, scope = r["row"], self._scope(table, r["row"], r["chat_id"])
                        where, args = (f"{id_col} = ? AND username = ?", (row, username)) if not msg else (f"{id_col} = ?", (row,))
                        values = conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE {where}", args).fetchone()
                        done = {}
                        for c in cols:
                            place = f"{table}.{c}"
                            plain = vault.unseal(old, username, scope, place, row, values[c])
                            done[c] = vault.seal(new, username, scope, place, row, plain)
                            if vault.unseal(new, username, scope, place, row, done[c]) != plain:
                                raise vault.VaultError("a value did not come back the same")
                        conn.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in done)} WHERE {where}", (*done.values(), *args))
                conn.execute("UPDATE account_keys SET holder = ?, wrapped = ?, proof = ?, created = ? WHERE username = ?",
                             (holder, wrapped, proof, _now_iso(), username))
                if holder == "device" and conn.execute("SELECT 1 FROM image_keys WHERE username = ?", (username,)).fetchone():
                    self._new_image_key(conn, username, new)      # a backup from while the lock was off can hold the key until now
                conn.execute("DELETE FROM locks WHERE username = ?", (username,))
                conn.executemany("INSERT INTO locks (username, kind, credential_id, box, created) VALUES (?, ?, ?, ?, ?)",
                                 [(username, *x, _now_iso()) for x in locks])
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            self._tidy(conn)

    @staticmethod
    def _tidy(conn: sqlite3.Connection) -> None:
        """No old ciphertext or old wrapped key in free pages or the log. The change itself is made already, so this may wait."""
        try:
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.OperationalError:
            pass

    @staticmethod
    def _scope(table: str, row: Any, chat_id: Any = None) -> str:
        return {"chats": f"chat:{row}", "messages": f"chat:{chat_id}", "files": f"file:{row}", "images": f"image:{row}"}.get(table, "account")

    def _seal(self, conn: sqlite3.Connection, username: str, table: str, row: Any, values: dict[str, Any],
              chat_id: Any = None) -> dict[str, Any]:
        """`values` (column -> text) ready to store."""
        if self._vault is None:
            return values
        key, scope = self._key(conn, username), self._scope(table, row, chat_id)
        return {c: vault.seal(key, username, scope, f"{table}.{c}", row, v) for c, v in values.items()}

    def _open(self, conn: sqlite3.Connection, username: str, table: str, row: dict[str, Any], id_col: str = "id",
              key: bytes | None = None) -> dict[str, Any]:
        """A row as a dict, with its encrypted columns readable."""
        d = dict(row)
        if self._vault is None:
            return d
        for c in next(cols for t, _, cols in SEALED if t == table):
            if vault.is_sealed(d.get(c)):
                key = key or self._key(conn, username)
                d[c] = vault.unseal(key, username, self._scope(table, d[id_col], d.get("chat_id")), f"{table}.{c}", d[id_col], d[c])
        return d

    def _store(self, conn: sqlite3.Connection, username: str, table: str, row: Any, values: dict[str, Any],
               chat_id: Any = None) -> None:
        """Fill the text columns of a row just inserted without them: the encryption needs the row's id."""
        try:
            v = self._seal(conn, username, table, row, values, chat_id)
            conn.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in v)} WHERE id = ?", (*v.values(), row))
        except BaseException:
            conn.rollback()                                # never leave the empty row behind
            raise

    @staticmethod
    def _owner(conn: sqlite3.Connection, chat_id: int) -> str:
        row = conn.execute("SELECT username FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if row is None:
            raise sqlite3.IntegrityError("no such chat")
        return row["username"]

    def vault_status(self) -> dict[str, dict[str, int]]:
        """Per table: how many text values are encrypted and how many are not. Counts only."""
        out = {}
        with self._lock:
            conn = self._connect()
            for table, _, cols in SEALED:
                n = {"encrypted": 0, "readable": 0}
                for c in cols:
                    r = conn.execute(f"SELECT COUNT({c}) AS n, COALESCE(SUM(substr(CAST({c} AS BLOB), 1, 4) = X'6476313A'), 0) AS e "
                                     f"FROM {table}").fetchone()
                    n["encrypted"] += r["e"]
                    n["readable"] += r["n"] - r["e"]
                    if table == "images" and self._pics:
                        r = conn.execute(f"SELECT COUNT({c}) AS n, COALESCE(SUM(substr({c}, 1, 4) = 'dv1:'), 0) AS e FROM pics.images").fetchone()
                        n["encrypted"] += r["e"]
                        n["readable"] += r["n"] - r["e"]
                out[table] = n
        return out

    def vault_convert(self, encrypt: bool) -> int:
        """Encrypt every readable value (or, to undo, decrypt every encrypted one). One transaction: all or nothing, and
        each value is opened again and compared before it replaces the old one. Returns how many values changed."""
        if self._vault is None:
            raise vault.VaultError("set VAULT_KEY first")
        changed = 0
        with self._lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                locked = {r["username"] for r in conn.execute("SELECT username FROM account_keys WHERE holder = 'device'")}
                if locked and not encrypt:
                    raise vault.VaultError(f"{len(locked)} account(s) are locked with a passkey; their owners must switch that off first")
                for table, id_col, cols in SEALED:
                    own = ("t.username, NULL AS chat_id FROM %s t" if table != "messages"
                           else "c.username, t.chat_id FROM %s t JOIN chats c ON c.id = t.chat_id") % table
                    ids = conn.execute(f"SELECT t.{id_col} AS row, {own}").fetchall()
                    for i in ids:
                        if i["username"] in locked:                # already encrypted, and not ours to open
                            continue
                        user, row, scope = i["username"], i["row"], self._scope(table, i["row"], i["chat_id"])
                        key, where = self._key(conn, user), f"{id_col} = ? AND username = ?" if table != "messages" else f"{id_col} = ? AND chat_id = ?"
                        args = (row, user if table != "messages" else i["chat_id"])
                        old = conn.execute(f"SELECT {', '.join(cols)} FROM {table} WHERE {where}", args).fetchone()
                        new = {}
                        for c in cols:
                            place, v = f"{table}.{c}", old[c]
                            try:
                                plain, sealed = vault.unseal(key, user, scope, place, row, v), vault.is_sealed(v)
                            except vault.VaultError:
                                if not encrypt:
                                    raise
                                plain, sealed = v, False          # someone typed "dv1:" themselves, before encryption
                            if v is None or sealed == encrypt:
                                continue
                            new[c] = vault.seal(key, user, scope, place, row, plain) if encrypt else plain
                            if encrypt and vault.unseal(key, user, scope, place, row, new[c]) != v:
                                raise vault.VaultError("a value did not come back the same")
                        if new:
                            conn.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in new)} WHERE {where}", (*new.values(), *args))
                            changed += len(new)
                if not encrypt:
                    conn.execute("DELETE FROM account_keys")
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            conn.execute("VACUUM")                                     # no old text left in free pages
            for _ in range(20):                                        # nor in the write-ahead log (a reader can hold it)
                if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0:
                    return changed
                time.sleep(0.25)
        raise vault.VaultError("done, but the write-ahead log is still in use: restart Dewdrop to clear it")

    def create_user(self, username: str, pw_hash: str, rights: list[str]) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "INSERT INTO users (username, pw_hash, rights, created) VALUES (?, ?, ?, ?)",
                (username, pw_hash, ",".join(sorted(rights)), _now_iso()),
            )
            self._make_key(conn, username)
            conn.commit()

    def user_count(self) -> int:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
            return row["c"]  # type: ignore[no-any-return]

    def seed_admin(self, username: str, password: str) -> None:
        """Create the first admin user when the users table is empty."""
        with self._lock:
            conn = self._connect()
            count: int = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            if count == 0:
                conn.execute(
                    "INSERT INTO users (username, pw_hash, rights, created) VALUES (?, ?, ?, ?)",
                    (username, hash_password(password), "admin", _now_iso()),
                )
                self._make_key(conn, username)
                conn.commit()

    def get_user(self, username: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if row is None:
                return None
            d = dict(row)
            d["rights"] = d["rights"].split(",")
            return d

    def get_user_by_hash(self, pw_hash: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT * FROM users WHERE pw_hash = ?", (pw_hash,)).fetchone()
            if row is None:
                return None
            d = dict(row)
            d["rights"] = d["rights"].split(",")
            return d

    def record_login_failure(self, key: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("INSERT OR IGNORE INTO login_failures (key, at) VALUES (?, ?)", (key, _now_iso()))
            conn.commit()

    def has_recent_failures(self, key: str, minutes: int = 15, limit: int = 5) -> bool:
        with self._lock:
            conn = self._connect()
            since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()   # same format as _now_iso
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM login_failures WHERE key = ? AND at >= ?",
                (key, since),
            ).fetchone()
            return (row["c"] or 0) >= limit  # type: ignore[no-any-return]

    def clear_failures(self, username: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM login_failures WHERE key IN (?, ?)",
                         (f"user:{username}", f"ip:temp"))
            conn.commit()

    def create_session(self, username: str, session_id: str, device_id: int | None = None) -> str:
        import hashlib
        id_hash = hashlib.sha256(session_id.encode()).hexdigest()
        exp_dt = datetime.now(timezone.utc) + timedelta(days=30)
        expires = exp_dt.isoformat()
        with self._lock:
            conn = self._connect()
            conn.execute(
                "INSERT INTO sessions (id_hash, username, created, expires, device_id) VALUES (?, ?, ?, ?, ?)",
                (id_hash, username, _now_iso(), expires, device_id),
            )
            conn.commit()
        return id_hash

    def get_session(self, id_hash: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM sessions WHERE id_hash = ?", (id_hash,)
            ).fetchone()
            if row is None:
                return None
            return dict(row)

    def delete_session(self, id_hash: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM sessions WHERE id_hash = ?", (id_hash,))
            conn.commit()

    def set_password_hash(self, username: str, pw_hash: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE users SET pw_hash = ? WHERE username = ?", (pw_hash, username))
            conn.commit()

    def delete_other_sessions(self, username: str, keep_id_hash: str) -> int:
        """End every session of `username` except `keep_id_hash`; returns how many were ended."""
        with self._lock:
            conn = self._connect()
            cur = conn.execute("DELETE FROM sessions WHERE username = ? AND id_hash != ?", (username, keep_id_hash))
            conn.commit()
            return cur.rowcount

    def delete_user_sessions(self, username: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
            conn.commit()

    def create_chat(self, username: str, profile: str = "general") -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO chats (username, title, profile, created, updated) VALUES (?, ?, ?, ?, ?)",
                (username, "", profile, now, now),
            )
            self._store(conn, username, "chats", cur.lastrowid, {"title": "New chat"})
            conn.commit()
            return {"id": cur.lastrowid, "title": "New chat", "profile": profile, "updated": now}

    def get_chat(self, chat_id: int, username: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM chats WHERE id = ? AND username = ?", (chat_id, username)
            ).fetchone()
            if row is None:
                return None
            return self._open(conn, username, "chats", row)

    def list_chats(self, username: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, title, profile, updated, folder_id FROM chats WHERE username = ? ORDER BY updated DESC",
                (username,),
            ).fetchall()
            key = self._key(conn, username) if rows and self._vault else None
            return [self._open(conn, username, "chats", r, key=key) for r in rows]

    def update_chat_title(self, chat_id: int, username: str, title: str) -> dict[str, Any] | None:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE chats SET title = ?, updated = ? WHERE id = ? AND username = ?",
                (self._seal(conn, username, "chats", chat_id, {"title": title})["title"], now, chat_id, username),
            )
            if cur.rowcount == 0:
                conn.rollback()
                return None
            conn.commit()
            return {"id": chat_id, "title": title}

    def delete_chat(self, chat_id: int, username: str) -> None:
        with self._lock:
            conn = self._connect()
            gone = [r[0] for r in conn.execute(                                    # its files go with it (SPEC §16.7)
                """SELECT DISTINCT mf.file_id FROM message_files mf JOIN messages m ON m.id = mf.message_id JOIN chats c ON c.id = m.chat_id
                   WHERE c.id = ? AND c.username = ?""", (chat_id, username))]
            conn.execute("DELETE FROM chats WHERE id = ? AND username = ?", (chat_id, username))
            conn.executemany("DELETE FROM files WHERE id = ? AND id NOT IN (SELECT file_id FROM message_files)", [(i,) for i in gone])
            conn.commit()

    def delete_unsent(self, username: str, file_id: int | None = None, before: str = "") -> bool:
        """Delete one upload that was never sent, or (no file_id) every picture that was uploaded before a time and never sent."""
        with self._lock:
            conn = self._connect()
            cur = conn.execute("DELETE FROM files WHERE username = ? AND id NOT IN (SELECT file_id FROM message_files) AND "
                               + ("id = ?" if file_id is not None else "kind = 'image' AND created < ?"), (username, before if file_id is None else file_id))
            conn.commit()
            return cur.rowcount > 0

    def add_message(self, chat_id: int, role: str, content: str,
                    tokens: int | None = None, tps: float | None = None,
                    stopped: bool = False, sources: list | None = None,
                    trail: list | None = None, verify: dict | None = None,
                    thinking: str = "", thought_s: float | None = None, drawn: list[int] | None = None) -> int:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO messages (chat_id, role, content, created, tokens, tps, stopped, thought_s) VALUES (?, ?, '', ?, ?, ?, ?, ?)",
                (chat_id, role, now, tokens, tps, 1 if stopped else 0, thought_s),
            )
            self._store(conn, self._owner(conn, chat_id), "messages", cur.lastrowid, {
                "content": content, "sources": json.dumps(sources or []), "trail": json.dumps(trail or []),
                "verify": json.dumps(verify) if verify is not None else None, "thinking": thinking or "",
                "drawn": json.dumps(drawn or [])}, chat_id)                      # also when there are none: which messages have pictures isn't readable either
            conn.commit()
            return cur.lastrowid

    def get_messages(self, chat_id: int, username: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            # Verify ownership
            owner = conn.execute(
                "SELECT username FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()
            if owner is None or owner["username"] != username:
                return []
            rows = conn.execute(
                """SELECT m.*, mf.file_id, f.name as file_name, f.size as file_size, f.kind as file_kind
                   FROM messages m
                   LEFT JOIN message_files mf ON m.id = mf.message_id
                   LEFT JOIN files f ON mf.file_id = f.id
                   WHERE m.chat_id = ?
                   ORDER BY m.created, m.id""",
                (chat_id,),
            ).fetchall()
            # Group by message id
            msgs: dict[int, dict[str, Any]] = {}
            key = self._key(conn, username) if rows and self._vault else None
            for r in rows:
                mid = r["id"]
                if mid not in msgs:
                    r = self._open(conn, username, "messages", r, key=key)
                    msgs[mid] = {
                        "id": mid,
                        "role": r["role"],
                        "content": r["content"],
                        "created": r["created"],
                        "tokens": r["tokens"],
                        "tps": r["tps"],
                        "stopped": bool(r["stopped"]),
                        "sources": json.loads(r["sources"] or "[]"),
                        "trail": json.loads(r["trail"] or "[]"),
                        "verify": json.loads(r["verify"]) if r["verify"] else None,
                        "thinking": r["thinking"] or "",
                        "thought_s": r["thought_s"],
                        "drawn": json.loads(r["drawn"] or "[]"),
                        "files": [],
                    }
                if r["file_id"] is not None:
                    msgs[mid]["files"].append({
                        "id": r["file_id"],
                        "name": self._open(conn, username, "files", {"id": r["file_id"], "name": r["file_name"]}, key=key)["name"],
                        "size": r["file_size"],
                        "kind": r["file_kind"],
                    })
            return list(msgs.values())

    def get_messages_for_completion(self, chat_id: int) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                """SELECT m.id, m.chat_id, m.role, m.content
                   FROM messages m
                   WHERE m.chat_id = ?
                    ORDER BY m.created, m.id""",
                 (chat_id,),
            ).fetchall()
            owner = self._owner(conn, chat_id) if rows else ""
            key = self._key(conn, owner) if rows and self._vault else None
            rows = [self._open(conn, owner, "messages", r, key=key) for r in rows]
            return [{"role": r["role"], "content": r["content"]} for r in rows]

    def add_file(self, username: str, name: str, size: int, content: bytes,
                 kind: str = "text", text: str | None = None, made: bool = False) -> int:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO files (username, name, size, content, created, kind, text, made) VALUES (?, '', ?, X'', ?, ?, NULL, ?)",
                (username, size, now, kind, int(made)),
            )
            self._store(conn, username, "files", cur.lastrowid, {"name": name, "content": content, "text": text})
            conn.commit()
            return cur.lastrowid

    def get_file(self, file_id: int, username: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            if username:
                row = conn.execute(
                    "SELECT * FROM files WHERE id = ? AND username = ?", (file_id, username)
                ).fetchone()
            else:
                row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None:
                return None
            return self._open(conn, row["username"], "files", row)

    def get_file_texts(self, ids: list[int], username: str) -> dict[int, dict[str, Any]]:
        """The stored texts of these files of this person, without their contents."""
        with self._lock:
            conn = self._connect()
            rows = conn.execute(f"SELECT id, text FROM files WHERE username = ? AND id IN ({','.join('?' * len(ids))})", (username, *ids)).fetchall() if ids else []
            key = self._key(conn, username) if rows and self._vault else None
            return {r["id"]: dict(self._open(conn, username, "files", {"id": r["id"], "text": r["text"]}, key=key)) for r in rows}

    def get_file_content(self, file_id: int) -> bytes | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT id, username, content FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None:
                return None
            return self._open(conn, row["username"], "files", row)["content"]

    def get_file_text(self, file_id: int) -> str | None:
        """The text read from a file (SPEC §16.1): its `text`, or for older rows its content decoded (UTF-8, replace)."""
        with self._lock:
            conn = self._connect()
            row = conn.execute("SELECT id, username, text, content FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None:
                return None
            row = self._open(conn, row["username"], "files", row)
            if row["text"] is not None:
                return row["text"]
            return bytes(row["content"]).decode("utf-8", "replace")

    def get_message(self, message_id: int, username: str) -> dict[str, Any] | None:
        """One message of one of this user's chats (with its chat_id), or None (SPEC §16.5)."""
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT m.* FROM messages m JOIN chats c ON c.id = m.chat_id WHERE m.id = ? AND c.username = ?",
                (message_id, username)).fetchone()
            if row is None:
                return None
            d = self._open(conn, username, "messages", row)
            d["sources"] = json.loads(d.get("sources") or "[]")
            return d

    def add_message_files(self, message_id: int, file_ids: list[int]) -> None:
        with self._lock:
            conn = self._connect()
            for fid in file_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO message_files (message_id, file_id) VALUES (?, ?)",
                    (message_id, fid),
                )
            conn.commit()

    def create_invite(self, rights: list[str], note: str | None = None) -> dict[str, Any]:
        import hashlib
        import secrets
        token = secrets.token_urlsafe(24)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = _now_iso()
        expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO invites (token_hash, rights, note, created, expires) VALUES (?, ?, ?, ?, ?)",
                (token_hash, ",".join(sorted(rights)), note, now, expires),
            )
            conn.commit()
            return {"id": cur.lastrowid, "token": token, "rights": sorted(rights),
                    "note": note, "created": now, "expires": expires}

    def get_invite_by_token_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM invites WHERE token_hash = ? AND deleted = 0", (token_hash,)
            ).fetchone()
            if row is None:
                return None
            d = dict(row)
            d["rights"] = d["rights"].split(",")
            return d

    def use_invite(self, token_hash: str, username: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE invites SET used_by = ? WHERE token_hash = ?",
                (username, token_hash),
            )
            conn.commit()

    def accept_invite(self, token_hash: str, username: str, pw_hash: str) -> list[str] | str:
        """Burn the invite and create the account in ONE transaction (SPEC §3): two people opening the same link at
        once cannot both get an account. Returns the rights, or "invalid" / "taken"."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    "UPDATE invites SET used_by = ? WHERE token_hash = ? AND used_by IS NULL AND deleted = 0 AND expires > ?",
                    (username, token_hash, _now_iso()))
                if cur.rowcount != 1:
                    conn.rollback()
                    return "invalid"
                if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                    conn.rollback()
                    return "taken"
                rights = conn.execute("SELECT rights FROM invites WHERE token_hash = ?", (token_hash,)).fetchone()["rights"]
                conn.execute("INSERT INTO users (username, pw_hash, rights, created, last_login) VALUES (?, ?, ?, ?, ?)",
                             (username, pw_hash, rights, _now_iso(), _now_iso()))
                self._make_key(conn, username)
                conn.commit()
                return rights.split(",")
            except Exception:
                conn.rollback()
                raise

    def delete_invite(self, invite_id: int) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE invites SET deleted = 1 WHERE id = ?", (invite_id,))
            conn.commit()

    def list_invites(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, rights, note, created, expires, used_by FROM invites WHERE deleted = 0 ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT username, rights, created, last_login FROM users ORDER BY created"
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["rights"] = d["rights"].split(",")
                out.append(d)
            return out

    def delete_user(self, username: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM sessions WHERE username = ?", (username,))
            conn.execute("DELETE FROM devices WHERE username = ?", (username,))
            conn.execute("DELETE FROM device_links WHERE username = ?", (username,))
            conn.execute("DELETE FROM chats WHERE username = ?", (username,))
            conn.execute("DELETE FROM files WHERE username = ?", (username,))
            conn.execute("DELETE FROM passkeys WHERE username = ?", (username,))
            conn.execute("DELETE FROM folders WHERE username = ?", (username,))
            conn.execute("DELETE FROM profile_settings WHERE username = ?", (username,))
            conn.execute("DELETE FROM sources WHERE username = ?", (username,))
            conn.execute("DELETE FROM locks WHERE username = ?", (username,))
            conn.execute("DELETE FROM browser_sites WHERE username = ?", (username,))
            conn.execute("DELETE FROM browser_any WHERE username = ?", (username,))
            conn.execute("DELETE FROM browser_logins WHERE username = ?", (username,))
            for table in self._image_tables():
                conn.execute(f"DELETE FROM {table} WHERE username = ?", (username,))
            conn.execute("DELETE FROM image_keys WHERE username = ?", (username,))
            conn.execute("DELETE FROM account_keys WHERE username = ?", (username,))
            conn.execute("DELETE FROM users WHERE username = ?", (username,))
            conn.commit()

    def set_user_rights(self, username: str, rights: list[str]) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE users SET rights = ? WHERE username = ?", (",".join(sorted(rights)), username))
            conn.commit()

    def update_user_theme(self, username: str, theme: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE users SET theme = ? WHERE username = ?", (theme, username))
            conn.commit()

    def set_last_login(self, username: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE users SET last_login = ? WHERE username = ?", (_now_iso(), username))
            conn.commit()

    def add_message_at(self, chat_id: int, role: str, content: str, created: str) -> int:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO messages (chat_id, role, content, created, tokens, tps) VALUES (?, ?, '', ?, NULL, NULL)",
                (chat_id, role, created),
            )
            self._store(conn, self._owner(conn, chat_id), "messages", cur.lastrowid,
                        {"content": content, "sources": "[]", "trail": "[]", "thinking": ""}, chat_id)
            conn.commit()
            return cur.lastrowid

    def reset_chat_usage(self, chat_id: int) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE chats SET last_prompt_tokens = NULL, last_completion_tokens = NULL WHERE id = ?",
                (chat_id,),
            )
            conn.commit()

    def add_passkey(self, username: str, credential_id: bytes, public_key: bytes,
                    sign_count: int, name: str) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO passkeys (username, credential_id, public_key, sign_count, name, created) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (username, credential_id, public_key, sign_count, name, now),
            )
            conn.commit()
            return {"id": cur.lastrowid, "name": name, "created": now}

    def list_passkeys(self, username: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, name, created, last_used, credential_id FROM passkeys "
                "WHERE username = ? ORDER BY id",
                (username,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_passkey(self, credential_id: bytes) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM passkeys WHERE credential_id = ?", (credential_id,)
            ).fetchone()
            if row is None:
                return None
            return dict(row)

    def delete_passkey(self, passkey_id: int, username: str) -> bool:
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM locks WHERE username = ? AND credential_id = "
                         "(SELECT credential_id FROM passkeys WHERE id = ? AND username = ?)", (username, passkey_id, username))
            cur = conn.execute(
                "DELETE FROM passkeys WHERE id = ? AND username = ?",
                (passkey_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    def touch_passkey(self, passkey_id: int, sign_count: int) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE passkeys SET sign_count = ?, last_used = ? WHERE id = ?",
                (sign_count, _now_iso(), passkey_id),
            )
            conn.commit()

    def put_challenge(self, key_hash: str, kind: str, username: str | None,
                      challenge: bytes, ttl: float = 300) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "DELETE FROM webauthn_challenges WHERE expires < ?",
                (time.time(),),
            )
            conn.execute(
                "INSERT OR REPLACE INTO webauthn_challenges (key_hash, kind, username, challenge, expires) "
                "VALUES (?, ?, ?, ?, ?)",
                (key_hash, kind, username, challenge, time.time() + ttl),
            )
            conn.commit()

    def take_challenge(self, key_hash: str, kind: str) -> tuple[bytes, str] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM webauthn_challenges WHERE key_hash = ? AND kind = ?",
                (key_hash, kind),
            ).fetchone()
            conn.execute(
                "DELETE FROM webauthn_challenges WHERE key_hash = ?",
                (key_hash,),
            )
            conn.commit()
            if row is None:
                return None
            d = dict(row)
            if d["expires"] < time.time():  # type: ignore[operator]
                return None
            username = d["username"] or ""
            return (d["challenge"], username)  # type: ignore[return-value]

    def create_folder(self, username: str, name: str) -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO folders (username, name, created) VALUES (?, ?, ?)",
                (username, "", now),
            )
            self._store(conn, username, "folders", cur.lastrowid, {"name": name})
            conn.commit()
            return {"id": cur.lastrowid, "name": name, "created": now}

    def list_folders(self, username: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT id, name, created FROM folders WHERE username = ? ORDER BY id",
                (username,),
            ).fetchall()
            return sorted((self._open(conn, username, "folders", r) for r in rows), key=lambda f: (f["name"].lower(), f["id"]))

    def get_folder(self, folder_id: int, username: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM folders WHERE id = ? AND username = ?",
                (folder_id, username),
            ).fetchone()
            if row is None:
                return None
            return self._open(conn, username, "folders", row)

    def rename_folder(self, folder_id: int, username: str, name: str) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE folders SET name = ? WHERE id = ? AND username = ?",
                (self._seal(conn, username, "folders", folder_id, {"name": name})["name"], folder_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_folder(self, folder_id: int, username: str) -> bool:
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE chats SET folder_id = NULL WHERE folder_id = ? AND username = ?",
                (folder_id, username),
            )
            cur = conn.execute(
                "DELETE FROM folders WHERE id = ? AND username = ?",
                (folder_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    def set_chat_folder(self, chat_id: int, username: str, folder_id: int | None) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "UPDATE chats SET folder_id = ? WHERE id = ? AND username = ?",
                (folder_id, chat_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    # TODO (task R01): folders and stopped answers (chat/SPEC.md §11). Tests: test_step_round2.py
    #   1. Add to _SCHEMA:  folders(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL,
    #      name TEXT NOT NULL, created TEXT NOT NULL)
    #   2. In init_schema, after executescript (existing databases have the old tables!):
    #        cols = {r["name"] for r in conn.execute("PRAGMA table_info(chats)")}
    #        if "folder_id" not in cols: ALTER TABLE chats ADD COLUMN folder_id INTEGER DEFAULT NULL
    #      and the same for messages: "stopped" -> ALTER TABLE messages ADD COLUMN stopped INTEGER NOT NULL DEFAULT 0
    #   3. list_chats also selects folder_id. add_message gets a keyword `stopped: bool = False` and stores 1/0.
    #      get_messages puts "stopped": bool(r["stopped"]) in every message dict.
    #   4. delete_user also deletes the user's folders.
    #   5. New methods (each with self._lock and self._connect(), like the others):
    #      create_folder(username, name) -> {"id", "name", "created"}
    #      list_folders(username) -> [{"id", "name", "created"}] ORDER BY name COLLATE NOCASE, id
    #      get_folder(folder_id, username) -> that dict or None (None for someone else's folder)
    #      rename_folder(folder_id, username, name) -> True if a row changed
    #      delete_folder(folder_id, username) -> True if deleted; then also
    #         UPDATE chats SET folder_id = NULL WHERE folder_id = ? AND username = ?
    #      set_chat_folder(chat_id, username, folder_id or None) -> True if the chat is yours and changed

    def get_profile_settings(self, username: str, profile: str) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM profile_settings WHERE username = ? AND profile = ?",
                (username, profile),
            ).fetchone()
            if row is None:
                return {"instructions": "", "web": True, "seeded": False}
            d = self._open(conn, username, "profile_settings", row, "profile")
            return {"instructions": d["instructions"], "web": bool(d["web"]), "seeded": bool(d["seeded"])}

    def set_profile_settings(self, username: str, profile: str, **fields: Any) -> None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM profile_settings WHERE username = ? AND profile = ?",
                (username, profile),
            ).fetchone()
            if row is None:
                current = {"instructions": "", "web": True, "seeded": False}
            else:
                row = self._open(conn, username, "profile_settings", row, "profile")
                current = {"instructions": row["instructions"], "web": bool(row["web"]), "seeded": int(row["seeded"])}
            for k in ("instructions", "web", "seeded"):
                if k in fields:
                    current[k] = fields[k]
            conn.execute(
                "INSERT OR REPLACE INTO profile_settings (username, profile, instructions, web, seeded) VALUES (?, ?, ?, ?, ?)",
                (username, profile, self._seal(conn, username, "profile_settings", profile,
                                               {"instructions": current["instructions"]})["instructions"], 1 if current["web"] else 0, int(current["seeded"])),
            )
            conn.commit()

    def seed_version(self, username: str, profile: str) -> int:
        """Which default list this profile last got (the raw `seeded` column: 0 never, 1 the first list, 2 ...)."""
        with self._lock:
            row = self._connect().execute(
                "SELECT seeded FROM profile_settings WHERE username = ? AND profile = ?", (username, profile),
            ).fetchone()
            return int(row["seeded"]) if row else 0

    # ── the browser (SPEC §21): sites the model may use, and the logins, per way out ("home" or "vpn")

    def browser_sites(self, username: str, way: str) -> list[str]:
        return [r["site"] for r in self._browser_rows(username, way, "browser_sites")]

    def _browser_rows(self, username: str, way: str, table: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(f"SELECT * FROM {table} WHERE username = ? AND way = ? ORDER BY id", (username, way)).fetchall()
            return [self._open(conn, username, table, r) for r in rows]

    def _add_browser_row(self, username: str, way: str, table: str, values: dict[str, str]) -> None:
        conn = self._connect()
        cur = conn.execute(f"INSERT INTO {table} (username, way, {next(iter(values))}, created) VALUES (?, ?, '', ?)", (username, way, _now_iso()))
        self._store(conn, username, table, cur.lastrowid, values)

    def add_browser_site(self, username: str, way: str, site: str) -> None:
        with self._lock:
            if site and site not in self.browser_sites(username, way):
                self._add_browser_row(username, way, "browser_sites", {"site": site})
                self._connect().commit()

    def remove_browser_site(self, username: str, way: str, site: str) -> None:
        with self._lock:
            for r in self._browser_rows(username, way, "browser_sites"):
                if r["site"] == site:
                    self._connect().execute("DELETE FROM browser_sites WHERE id = ?", (r["id"],))
            self._connect().commit()

    def browser_any(self, username: str, way: str) -> bool:
        """May the model ask to open an address that it came up with itself? Off until the user turns it on."""
        with self._lock:
            return self._connect().execute("SELECT 1 FROM browser_any WHERE username = ? AND way = ?", (username, way)).fetchone() is not None

    def set_browser_any(self, username: str, way: str, on: bool) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("INSERT OR IGNORE INTO browser_any (username, way) VALUES (?, ?)" if on else "DELETE FROM browser_any WHERE username = ? AND way = ?", (username, way))
            conn.commit()

    def browser_state(self, username: str, way: str) -> dict[str, Any] | None:
        rows = self._browser_rows(username, way, "browser_logins")
        return json.loads(rows[-1]["state"]) if rows else None

    def set_browser_state(self, username: str, way: str, state: dict[str, Any] | None) -> None:
        """None forgets every login."""
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM browser_logins WHERE username = ? AND way = ?", (username, way))
            if state is not None:
                self._add_browser_row(username, way, "browser_logins", {"state": json.dumps(state)})
            conn.commit()

    # ── images (SPEC §22): the text, the settings and the key of each picture; the pictures are files

    def _image_tables(self) -> tuple[str, ...]:
        return ("main.images", "pics.images") if self._pics else ("main.images",)

    def _new_image_key(self, conn: sqlite3.Connection, username: str, account_key: bytes) -> str:
        """A key for the image rows from now on. Older rows keep theirs. The caller commits."""
        tag = os.urandom(16).hex()
        row = conn.execute("INSERT INTO image_keys (username, tag, key, created) VALUES (?, ?, '', ?)", (username, tag, _now_iso())).lastrowid
        conn.execute("UPDATE image_keys SET key = ? WHERE id = ?",
                     (vault.seal(account_key, username, "account", "image_keys.key", row, base64.b64encode(os.urandom(32)).decode()), row))
        return tag

    def _image_key(self, conn: sqlite3.Connection, username: str, tag: str) -> bytes | None:
        row = conn.execute("SELECT * FROM image_keys WHERE username = ? AND tag = ?", (username, tag)).fetchone()
        return base64.b64decode(self._open(conn, username, "image_keys", row)["key"]) if row else None

    def _image_key_now(self, conn: sqlite3.Connection, username: str) -> tuple[str, bytes]:
        """The newest key, for a new row. Stored for good before a row uses it: two files can't change in one step."""
        row = conn.execute("SELECT tag FROM image_keys WHERE username = ? ORDER BY id DESC LIMIT 1", (username,)).fetchone()
        tag = row["tag"] if row else self._new_image_key(conn, username, self._key(conn, username))
        conn.commit()
        return tag, self._image_key(conn, username, tag)  # type: ignore[return-value]

    @staticmethod
    def _seal_image(key: bytes, username: str, row: int, values: dict[str, str]) -> dict[str, str]:
        out = {c: vault.seal(key, username, f"image:{row}", f"images.{c}", row, values[c]) for c in ("prompt", "settings", "key")}
        if any(vault.unseal(key, username, f"image:{row}", f"images.{c}", row, v) != values[c] for c, v in out.items()):
            raise vault.VaultError("a value did not come back the same")
        return out

    def _move_images(self, conn: sqlite3.Connection, username: str) -> None:
        """Rows from before images.db: there first, and only when they are safe there, gone here. Stopped in between, it simply runs again.
        Needs the account open, so it runs when its owner looks at the images."""
        rows = conn.execute("SELECT * FROM main.images WHERE username = ?", (username,)).fetchall() if self._pics else []
        if not rows:
            return
        account_key = self._key(conn, username)
        tag, key = self._image_key_now(conn, username)
        try:
            for r in rows:
                v = self._seal_image(key, username, r["id"], self._open(conn, username, "images", r, key=account_key))
                conn.execute("INSERT OR REPLACE INTO pics.images (id, username, file, key_tag, prompt, settings, key, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             (r["id"], username, r["file"], tag, v["prompt"], v["settings"], v["key"], r["created"]))
            conn.commit()
            conn.executemany("DELETE FROM main.images WHERE id = ? AND username = ?", [(r["id"], username) for r in rows])
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        self._tidy(conn)

    def add_image(self, username: str, file: str, key: bytes, prompt: str, settings: dict[str, Any]) -> int:
        values = {"prompt": prompt, "settings": json.dumps(settings), "key": base64.b64encode(key).decode()}
        with self._lock:
            conn = self._connect()
            if not self._pics:
                cur = conn.execute("INSERT INTO images (username, file, prompt, settings, key, created) VALUES (?, ?, '', '', '', ?)",
                                   (username, file, _now_iso()))
                self._store(conn, username, "images", cur.lastrowid, values)
                conn.commit()
                return int(cur.lastrowid)
            self._move_images(conn, username)
            tag, image_key = self._image_key_now(conn, username)
            try:
                row = int(conn.execute("INSERT INTO pics.images (username, file, key_tag, prompt, settings, key, created) VALUES (?, ?, ?, '', '', '', ?)",
                                       (username, file, tag, _now_iso())).lastrowid)
                v = self._seal_image(image_key, username, row, values)
                conn.execute("UPDATE pics.images SET prompt = ?, settings = ?, key = ? WHERE id = ?", (v["prompt"], v["settings"], v["key"], row))
                conn.commit()
            except BaseException:
                conn.rollback()                            # never leave the empty row behind
                raise
            return row

    def _images(self, conn: sqlite3.Connection, username: str, where: str, args: tuple) -> list[dict[str, Any]]:
        """Rows of this account, readable. One whose key is gone (a database put back from an older backup) is left out."""
        self._move_images(conn, username)
        rows = conn.execute(f"SELECT * FROM {self._image_tables()[-1]} WHERE username = ? AND {where}", (username, *args)).fetchall()
        if self._pics:
            keys = {tag: self._image_key(conn, username, tag) for tag in {r["key_tag"] for r in rows}}
            rows = [r for r in rows if keys[r["key_tag"]]]
            out = [self._open(conn, username, "images", r, key=keys[r["key_tag"]]) for r in rows]
        else:
            key = self._key(conn, username) if rows and self._vault is not None else None
            out = [self._open(conn, username, "images", r, key=key) for r in rows]
        return [{**d, "settings": json.loads(d["settings"]), "key": base64.b64decode(d["key"])} for d in out]

    def get_image(self, image_id: int, username: str) -> dict[str, Any] | None:
        with self._lock:
            return next(iter(self._images(self._connect(), username, "id = ?", (image_id,))), None)

    def get_images(self, image_ids: list[int], username: str) -> dict[int, dict[str, Any]]:
        """The ones that are still there, by id."""
        with self._lock:
            marks = ",".join("?" * len(image_ids))
            return {r["id"]: r for r in self._images(self._connect(), username, f"id IN ({marks})", tuple(image_ids))} if image_ids else {}

    def list_images(self, username: str, before: int = 0, limit: int = 60) -> list[dict[str, Any]]:
        """Newest first; before: only older than this id."""
        with self._lock:
            return self._images(self._connect(), username, "(? = 0 OR id < ?) ORDER BY id DESC LIMIT ?", (before, before, limit))

    def delete_image(self, image_id: int, username: str) -> str | None:
        """The name of its file, which the caller deletes. Works on a locked account too: nothing is read."""
        file = None
        with self._lock:
            conn = self._connect()
            for table in self._image_tables():
                row = conn.execute(f"SELECT file FROM {table} WHERE id = ? AND username = ?", (image_id, username)).fetchone()
                if row:
                    file = row["file"]
                    conn.execute(f"DELETE FROM {table} WHERE id = ? AND username = ?", (image_id, username))
            conn.commit()
            if file and self._pics:
                conn.execute("PRAGMA pics.wal_checkpoint(TRUNCATE)").fetchone()       # nor in the log
            return file

    def image_files(self, username: str) -> list[str]:
        with self._lock:
            conn = self._connect()
            return list({r["file"] for t in self._image_tables() for r in conn.execute(f"SELECT file FROM {t} WHERE username = ?", (username,))})

    def images_today(self, username: str) -> int:
        with self._lock:
            conn = self._connect()
            return len({r["file"] for t in self._image_tables() for r in conn.execute(
                f"SELECT file FROM {t} WHERE username = ? AND substr(created, 1, 10) = ?", (username, _now_iso()[:10]))})

    def add_source(self, username: str, profile: str, kind: str, title: str,
                   domain: str = "", note: str = "", filters: Any = None, content: str = "") -> dict[str, Any]:
        now = _now_iso()
        if filters is None:
            filters = "{}"
        elif isinstance(filters, dict):
            filters = json.dumps(filters)
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO sources (username, profile, kind, title, domain, note, filters, content, enabled, created) "
                "VALUES (?, ?, ?, '', '', '', '{}', '', 1, ?)",
                (username, profile, kind, now),
            )
            self._store(conn, username, "sources", cur.lastrowid,
                        {"title": title, "domain": domain, "note": note, "filters": filters, "content": content})
            conn.commit()
            return self.get_source(cur.lastrowid, username)  # type: ignore[return-value]

    def list_sources(self, username: str, profile: str) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute(
                "SELECT * FROM sources WHERE username = ? AND profile = ? ORDER BY id",
                (username, profile),
            ).fetchall()
            out = []
            key = self._key(conn, username) if rows and self._vault else None
            for r in rows:
                d = self._open(conn, username, "sources", r, key=key)
                d["filters"] = json.loads(d["filters"])
                d["enabled"] = bool(d["enabled"])
                out.append(d)
            return out

    def get_source(self, source_id: int, username: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT * FROM sources WHERE id = ? AND username = ?",
                (source_id, username),
            ).fetchone()
            if row is None:
                return None
            d = self._open(conn, username, "sources", row)
            d["filters"] = json.loads(d["filters"])
            d["enabled"] = bool(d["enabled"])
            return d

    def update_source(self, source_id: int, username: str, **fields: Any) -> bool:
        known = {"title", "note", "enabled", "filters", "content"}
        plain = {k: json.dumps(v) if k == "filters" else v for k, v in fields.items() if k in known - {"enabled"}}
        rest = {"enabled": 1 if fields["enabled"] else 0} if "enabled" in fields else {}
        if not plain and not rest:
            return False
        with self._lock:
            conn = self._connect()
            if self._vault is not None and self.get_source(source_id, username) is None:
                return False
            vals = {**(self._seal(conn, username, "sources", source_id, plain) if plain else {}), **rest}
            cur = conn.execute(
                f"UPDATE sources SET {', '.join(f'{c} = ?' for c in vals)} WHERE id = ? AND username = ?",
                (*vals.values(), source_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_source(self, source_id: int, username: str) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "DELETE FROM sources WHERE id = ? AND username = ?",
                (source_id, username),
            )
            conn.commit()
            return cur.rowcount > 0

    # Notes (task E05): Clear Source v2 storage (chat/SPEC.md §13). Tests: test_step_research.py (storage parts),
    #   test_accept_evidence.py.
    #   1. init_schema migration, like "sources": messages gets trail TEXT NOT NULL DEFAULT '[]', verify TEXT DEFAULT NULL,
    #      thinking TEXT NOT NULL DEFAULT '' and thought_s REAL DEFAULT NULL when missing; users gets
    #      icon TEXT NOT NULL DEFAULT '' when missing (PRAGMA table_info(users)).
    #   2. add_message gets the keywords trail: list | None = None, verify: dict | None = None, thinking: str = "",
    #      thought_s: float | None = None; stored as json.dumps(trail or []), None or json.dumps(verify), thinking or "", thought_s.
    #   3. get_messages adds "trail": json.loads(...), "verify": json.loads(...) or None, "thinking", "thought_s".
    #   4. update_user_icon(username, icon): UPDATE users SET icon = ? WHERE username = ?
    # Done (task E05)

    def update_user_icon(self, username: str, icon: str) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE users SET icon = ? WHERE username = ?", (icon, username))
            conn.commit()

    def update_chat_usage(self, chat_id: int, prompt_tokens: int, completion_tokens: int) -> None:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            conn.execute(
                "UPDATE chats SET last_prompt_tokens = ?, last_completion_tokens = ?, updated = ? WHERE id = ?",
                (prompt_tokens, completion_tokens, now, chat_id),
            )
            conn.commit()

    # ── Devices and device links (SPEC §18) ──────────────────────────────

    def add_device(self, username: str, token_hash: str, how: str, label: str = "") -> int:
        now = _now_iso()
        with self._lock:
            conn = self._connect()
            cur = conn.execute(
                "INSERT INTO devices (username, token_hash, label, how, created, last_seen) VALUES (?, ?, ?, ?, ?, ?)",
                (username, token_hash, label[:120], how, now, now))
            conn.commit()
            return int(cur.lastrowid)

    def find_device(self, token_hash: str, max_idle_days: int) -> dict[str, Any] | None:
        """The active device for this cookie: not revoked, used within `max_idle_days`, its user still there."""
        since = (datetime.now(timezone.utc) - timedelta(days=max_idle_days)).isoformat()
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT d.* FROM devices d JOIN users u ON u.username = d.username "
                "WHERE d.token_hash = ? AND d.revoked IS NULL AND d.last_seen >= ?", (token_hash, since)).fetchone()
            return dict(row) if row else None

    def touch_device(self, device_id: int) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (_now_iso(), device_id))
            conn.commit()

    def list_devices(self, username: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            q = "SELECT id, username, label, how, created, last_seen FROM devices WHERE revoked IS NULL"
            rows = conn.execute(q + (" AND username = ?" if username else "") + " ORDER BY last_seen DESC",
                                (username,) if username else ()).fetchall()
            return [dict(r) for r in rows]

    def revoke_device(self, device_id: int) -> bool:
        """Revoke a device and end the sessions that were signed in on it (else the next visit would enrol it again)."""
        with self._lock:
            conn = self._connect()
            cur = conn.execute("UPDATE devices SET revoked = ? WHERE id = ? AND revoked IS NULL", (_now_iso(), device_id))
            conn.execute("DELETE FROM sessions WHERE device_id = ?", (device_id,))
            conn.commit()
            return cur.rowcount == 1

    def legacy_session(self, id_hash: str) -> dict[str, Any] | None:
        """A session from before the gate (no device yet) that has not expired: the one way a browser is enrolled
        without a link (SPEC §18.3)."""
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "SELECT s.* FROM sessions s JOIN users u ON u.username = s.username "
                "WHERE s.id_hash = ? AND s.device_id IS NULL AND s.expires > ?", (id_hash, _now_iso())).fetchone()
            return dict(row) if row else None

    def bind_session(self, id_hash: str, device_id: int) -> None:
        with self._lock:
            conn = self._connect()
            conn.execute("UPDATE sessions SET device_id = ? WHERE id_hash = ?", (device_id, id_hash))
            conn.commit()

    def create_device_link(self, username: str, token_hash: str, hours: int) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(hours=hours)).isoformat()
        with self._lock:
            conn = self._connect()
            cur = conn.execute("INSERT INTO device_links (username, token_hash, created, expires) VALUES (?, ?, ?, ?)",
                               (username, token_hash, now.isoformat(), expires))
            conn.commit()
            return {"id": cur.lastrowid, "username": username, "expires": expires}

    def use_device_link(self, token_hash: str) -> str | None:
        """Burn a device link (one atomic UPDATE); returns its username, or None if unknown, used, revoked or expired."""
        with self._lock:
            conn = self._connect()
            row = conn.execute(
                "UPDATE device_links SET used = ? WHERE token_hash = ? AND used IS NULL AND revoked IS NULL AND expires > ? "
                "RETURNING username", (_now_iso(), token_hash, _now_iso())).fetchone()
            conn.commit()
            if row is None or self.get_user(row["username"]) is None:
                return None
            return str(row["username"])

    def list_device_links(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            rows = conn.execute("SELECT id, username, created, expires, used FROM device_links WHERE revoked IS NULL "
                                "ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def revoke_device_link(self, link_id: int) -> bool:
        with self._lock:
            conn = self._connect()
            cur = conn.execute("UPDATE device_links SET revoked = ? WHERE id = ? AND used IS NULL AND revoked IS NULL",
                               (_now_iso(), link_id))
            conn.commit()
            return cur.rowcount == 1

    def open_invite(self, token_hash: str) -> bool:
        """True while an invite can still be accepted (not used, deleted or expired)."""
        with self._lock:
            conn = self._connect()
            return conn.execute("SELECT 1 FROM invites WHERE token_hash = ? AND used_by IS NULL AND deleted = 0 "
                                "AND expires > ?", (token_hash, _now_iso())).fetchone() is not None
