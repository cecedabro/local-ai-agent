"""Passkeys, setup codes, challenges and sessions in one small SQLite file. Codes and session ids are stored hashed."""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS passkeys (id BLOB PRIMARY KEY, public_key BLOB NOT NULL, sign_count INTEGER NOT NULL,
  name TEXT NOT NULL, login TEXT NOT NULL, created REAL NOT NULL, last_used REAL);
CREATE TABLE IF NOT EXISTS codes (hash TEXT PRIMARY KEY, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS challenges (hash TEXT PRIMARY KEY, kind TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY, passkey BLOB NOT NULL, login TEXT NOT NULL,
  created REAL NOT NULL, seen REAL NOT NULL);
"""


def digest(value: str | bytes) -> str:
    """What we store instead of a code or session id, so a stolen database gives no access."""
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


class Store:
    """The database of the terminal app. clock can be replaced in tests."""

    def __init__(self, path: Path, clock=time.time) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.clock = clock
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        os.chmod(path, 0o600)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    # setup codes: made on the command line only, one use, 10 minutes
    def new_code(self, ttl: int = 600) -> str:
        """A new code replaces the old one, so there is never more than one."""
        code = secrets.token_hex(10)
        self.db.execute("DELETE FROM codes")
        self.db.execute("INSERT INTO codes VALUES (?, ?)", (digest(code), self.clock() + ttl))
        return code

    def code_valid(self, code: str) -> bool:
        """Looks without using the code up."""
        return bool(self.db.execute("SELECT 1 FROM codes WHERE hash=? AND expires>?", (digest(code), self.clock())).fetchone())

    def use_code(self, code: str) -> bool:
        """True once for each code."""
        return self.db.execute("DELETE FROM codes WHERE hash=? AND expires>?", (digest(code), self.clock())).rowcount == 1

    # WebAuthn challenges: one use, 5 minutes
    def add_challenge(self, challenge: bytes, kind: str) -> None:
        self.db.execute("DELETE FROM challenges WHERE expires<=?", (self.clock(),))
        self.db.execute(
            "DELETE FROM challenges WHERE hash IN (SELECT hash FROM challenges ORDER BY expires DESC LIMIT -1 OFFSET 50)"
        )
        self.db.execute("INSERT INTO challenges VALUES (?, ?, ?)", (digest(challenge), kind, self.clock() + 300))

    def use_challenge(self, challenge: bytes, kind: str) -> bool:
        """True once for each challenge."""
        return (
            self.db.execute(
                "DELETE FROM challenges WHERE hash=? AND kind=? AND expires>?", (digest(challenge), kind, self.clock())
            ).rowcount
            == 1
        )

    # passkeys
    def add_passkey(self, pid: bytes, key: bytes, count: int, name: str, login: str) -> None:
        self.db.execute("INSERT INTO passkeys VALUES (?,?,?,?,?,?,NULL)", (pid, key, count, name, login, self.clock()))

    def passkey(self, pid: bytes) -> tuple[bytes, int, str] | None:
        """(public key, sign count, Tailscale login)."""
        return self.db.execute("SELECT public_key, sign_count, login FROM passkeys WHERE id=?", (pid,)).fetchone()

    def passkeys(self) -> list[tuple]:
        return self.db.execute("SELECT id, name, login, created, last_used FROM passkeys ORDER BY created").fetchall()

    def used_passkey(self, pid: bytes, count: int) -> None:
        self.db.execute("UPDATE passkeys SET sign_count=?, last_used=? WHERE id=?", (count, self.clock(), pid))

    def remove_passkey(self, pid: bytes) -> bool:
        """Removes a passkey and ends the sessions that were opened with it."""
        self.db.execute("DELETE FROM sessions WHERE passkey=?", (pid,))
        return self.db.execute("DELETE FROM passkeys WHERE id=?", (pid,)).rowcount == 1

    # sessions
    def new_session(self, pid: bytes, login: str) -> str:
        sid = secrets.token_urlsafe(32)
        now = self.clock()
        self.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (digest(sid), pid, login, now, now))
        return sid

    def session_ok(self, sid: str, login: str, idle: int, longest: int) -> bool:
        """True when this session exists, belongs to this Tailscale login, was used lately and is not too old."""
        now = self.clock()
        self.db.execute("DELETE FROM sessions WHERE seen<=? OR created<=?", (now - idle, now - longest))
        return bool(self.db.execute("SELECT 1 FROM sessions WHERE hash=? AND login=?", (digest(sid), login)).fetchone())

    def touch(self, sid: str) -> None:
        """The session was used just now."""
        self.db.execute("UPDATE sessions SET seen=? WHERE hash=?", (self.clock(), digest(sid)))

    def end_session(self, sid: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE hash=?", (digest(sid),))

    def end_all(self) -> None:
        self.db.execute("DELETE FROM sessions")
