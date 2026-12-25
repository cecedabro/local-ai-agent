"""The cards: one row per request. A card is shown as it was made, can be approved once, and only for five minutes."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

GOOD_FOR = 300
SCHEMA = """CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, action TEXT NOT NULL, title TEXT NOT NULL, lines TEXT NOT NULL,
  reason TEXT NOT NULL, data TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL)"""
FIELDS = "id, action, title, lines, reason, status, note, created, updated"


class Cards:
    """The life of a card: waiting -> running -> done or failed. Or from waiting to declined, answered, cancelled or expired."""

    def __init__(self, path: Path, now: Callable[[], float] = time.time) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock, self.now = threading.Lock(), now
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        self.db.execute(SCHEMA)
        # what was running when this program stopped may be half done: never run it again by itself
        self.db.execute(
            "UPDATE cards SET status='failed', note='interrupted by a restart; check it yourself' WHERE status='running'"
        )

    def _run(self, sql: str, *args: object) -> sqlite3.Cursor:
        return self.db.execute(sql, args)

    def _expire(self) -> None:
        """Ends cards that waited too long. Called before every look, so no timer is needed."""
        self._run(
            "UPDATE cards SET status='expired', updated=? WHERE status='waiting' AND created<?", self.now(), self.now() - GOOD_FOR
        )

    def add(self, action: str, title: str, lines: list[str], reason: str, data: dict) -> str | None:
        """None when another card still waits: one question at a time."""
        with self.lock:
            self._expire()
            if self._run("SELECT 1 FROM cards WHERE status='waiting'").fetchone():
                return None
            new, now = secrets.token_urlsafe(12), self.now()
            self._run(
                "INSERT INTO cards (id, action, title, lines, reason, data, status, created, updated) VALUES (?,?,?,?,?,?,'waiting',?,?)",
                new,
                action,
                title,
                json.dumps(lines),
                reason,
                json.dumps(data),
                now,
                now,
            )
            return new

    def settle(self, card: str, status: str, note: str = "") -> tuple[str, dict] | None:
        """From waiting to status, once. Returns (action, data), or None when it was not waiting any more."""
        with self.lock:
            self._expire()
            if (
                self._run(
                    "UPDATE cards SET status=?, note=?, updated=? WHERE id=? AND status='waiting'", status, note, self.now(), card
                ).rowcount
                != 1
            ):
                return None
            action, data = self._run("SELECT action, data FROM cards WHERE id=?", card).fetchone()
            return action, json.loads(data)

    def progress(self, card: str, status: str, note: str) -> None:
        """A new status or note for a card that is running."""
        with self.lock:
            self._run(
                "UPDATE cards SET status=?, note=?, updated=? WHERE id=? AND status='running'",
                status,
                note[:600],
                self.now(),
                card,
            )

    def _dict(self, row: tuple) -> dict:
        card = dict(zip(FIELDS.split(", "), row, strict=True))
        return {**card, "lines": json.loads(card["lines"]), "left": max(0, int(card["created"] + GOOD_FOR - self.now()))}

    def get(self, card: str) -> dict | None:
        with self.lock:
            self._expire()
            row = self._run(f"SELECT {FIELDS} FROM cards WHERE id=?", card).fetchone()
            return self._dict(row) if row else None

    def recent(self) -> list[dict]:
        """The cards of the last hour, for the page. The data for the run is left out."""
        with self.lock:
            self._expire()
            rows = self._run(
                f"SELECT {FIELDS} FROM cards WHERE updated>? ORDER BY created DESC LIMIT 5", self.now() - 3600
            ).fetchall()
            return [self._dict(r) for r in rows]
