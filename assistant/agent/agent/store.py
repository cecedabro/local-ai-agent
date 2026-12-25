"""The conversations, in one SQLite file. The newest chat is the open one."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL, role TEXT NOT NULL,
  text TEXT NOT NULL, steps TEXT NOT NULL DEFAULT '[]', done INTEGER NOT NULL, created REAL NOT NULL);
"""
KEEP_CHATS = 30


class Store:
    """One database connection with a lock around it, because the page reads while the agent writes."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
        self.db.executescript(SCHEMA)
        self.db.execute("UPDATE messages SET done=1, text=text || ' [stopped: the assistant was restarted]' WHERE done=0")
        if not self.chat():
            self.new_chat()

    def _run(self, sql: str, *args: object) -> list[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def chat(self) -> int:
        """The number of the open chat; 0 when there is none yet."""
        return self._run("SELECT COALESCE(MAX(id), 0) FROM chats")[0][0]

    def new_chat(self) -> None:
        """Opens an empty chat and throws the oldest ones away."""
        self._run("INSERT INTO chats (created) VALUES (?)", time.time())
        old = self.chat() - KEEP_CHATS
        self._run("DELETE FROM messages WHERE chat<=?", old)
        self._run("DELETE FROM chats WHERE id<=?", old)

    def add(self, role: str, text: str, done: bool = True) -> int:
        """Adds a message to the open chat and returns its number."""
        with self.lock:
            return (
                self.db.execute(
                    "INSERT INTO messages (chat, role, text, done, created) VALUES ((SELECT MAX(id) FROM chats),?,?,?,?)",
                    (role, text, int(done), time.time()),
                ).lastrowid
                or 0
            )

    def update(self, mid: int, text: str, steps: list[dict], done: bool) -> None:
        """Writes the answer so far, with the steps that were taken for it."""
        self._run("UPDATE messages SET text=?, steps=?, done=? WHERE id=?", text, json.dumps(steps), int(done), mid)

    def messages(self) -> list[dict]:
        return [
            {"id": i, "role": r, "text": t, "steps": json.loads(s), "done": bool(d), "at": at}
            for i, r, t, s, d, at in self._run(
                "SELECT id, role, text, steps, done, created FROM messages WHERE chat=(SELECT MAX(id) FROM chats) ORDER BY id"
            )
        ]
