"""Documentation that works without internet: one SQLite file with a full-text index, made by build_docs.py in the image."""

from __future__ import annotations

import contextlib
import re
import sqlite3
import threading

from .registry import Found, ToolError

STOP = set("a an and are can do does for from how i in is it my of on or the to use what when which why with".split())


class Docs:
    """The documentation in the image. It is opened read-only."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock, self._pages = threading.Lock(), {}

    def _open(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)

    def pages(self) -> dict[str, tuple[str, str, int, int]]:
        """Every page as a path, such as kubernetes/tasks/drain: (title, address, first row, last row)."""
        with self.lock:
            if self._pages:
                return self._pages
            found: dict[str, tuple[str, str, int, int]] = {}
            try:
                with contextlib.closing(self._open()) as db:
                    for row, title, url, part in db.execute("SELECT rowid, title, url, part FROM docs ORDER BY rowid"):
                        path = re.sub(
                            r"^https://(kubernetes\.io/docs|docs\.k3s\.io|manpages\.debian\.org/bookworm|github\.com/tldr-pages/tldr/blob/main/pages)/",
                            "",
                            url,
                        )
                        path = path.strip("/").removesuffix(".en.html").removesuffix(".md") or "start"
                        if part == "linux":
                            path = ("examples/" if "tldr-pages" in url else "manuals/") + path.split("/", 1)[-1]
                        old = found.get(f"{part}/{path}")
                        if not old or old[1] == url:  # a page is a run of rows
                            found[f"{part}/{path}"] = (
                                old[0]
                                if old
                                else re.sub(r"^[^:]*: |, .*$", "", title)
                                if part != "linux"
                                else title.split(",")[0],
                                url,
                                old[2] if old else row,
                                row,
                            )
            except sqlite3.Error as e:
                raise ToolError("the documentation cannot be opened") from e
            self._pages = found
            return found

    def page(self, path: str) -> tuple[str, str, str]:
        """(title, address, text) of one page."""
        got = self.pages().get(path)
        if not got:
            raise ToolError("no such page")
        title, url, first, last = got
        try:
            with contextlib.closing(self._open()) as db:
                rows = db.execute("SELECT body FROM docs WHERE rowid BETWEEN ? AND ? ORDER BY rowid", (first, last)).fetchall()
        except sqlite3.Error as e:
            raise ToolError("the documentation cannot be opened") from e
        return title, url, "\n\n".join(r[0] for r in rows)

    def search_docs(self, words: str, about: str = "") -> Found:
        """The four best parts, each from another page. A word in a title counts eight times as much as one in the text."""
        want = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if w not in STOP][:12]
        if not want:
            raise ToolError("use some English search words")
        sql = (
            "SELECT rowid, title, url, body FROM docs WHERE docs MATCH ?"
            + (" AND part = ?" if about else "")
            + " ORDER BY bm25(docs, 8.0, 0.0, 1.0, 0.0) LIMIT 12"
        )
        out: list[dict] = []
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                for row, title, url, body in db.execute(
                    sql, (" OR ".join(f'"{w}"' for w in want), *([about] if about else []))
                ).fetchall():
                    if any(url == x["url"] for x in out) or len(out) == 4:
                        continue  # at most one part of each page
                    for (more,) in db.execute(
                        "SELECT body FROM docs WHERE rowid > ? AND rowid < ? AND url = ? ORDER BY rowid", (row, row + 4, url)
                    ):
                        if len(body) + len(more) > 1500:
                            break
                        body += "\n\n" + more  # a short part says little without what comes after it
                    out.append({"title": title, "url": url, "text": body})
            finally:
                db.close()
        except sqlite3.Error as e:
            raise ToolError("the documentation cannot be opened") from e
        return Found("" if out else "nothing in the documentation has those words", out)
