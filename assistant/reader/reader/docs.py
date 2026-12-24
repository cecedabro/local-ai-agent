"""Documentation that works without internet: one SQLite file with a full-text index, made by build_docs.py in the image."""
from __future__ import annotations

import re
import sqlite3

from .registry import Found, ToolError

STOP = set("a an and are can do does for from how i in is it my of on or the to use what when which why with".split())


class Docs:
    def __init__(self, path: str) -> None:
        self.path = path

    def search_docs(self, words: str, about: str = "") -> Found:
        want = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if w not in STOP][:12]
        if not want:
            raise ToolError("use some English search words")
        sql = "SELECT rowid, title, url, body FROM docs WHERE docs MATCH ?" + (" AND part = ?" if about else "") + \
            " ORDER BY bm25(docs, 8.0, 0.0, 1.0, 0.0) LIMIT 12"
        out: list[dict] = []
        try:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                for row, title, url, body in db.execute(sql, (" OR ".join(f'"{w}"' for w in want), *([about] if about else []))).fetchall():
                    if any(url == x["url"] for x in out) or len(out) == 4:
                        continue                              # at most one part of each page
                    for (more,) in db.execute("SELECT body FROM docs WHERE rowid > ? AND rowid < ? AND url = ? ORDER BY rowid", (row, row + 4, url)):
                        if len(body) + len(more) > 1500:
                            break
                        body += "\n\n" + more                 # a short part says little without what comes after it
                    out.append({"title": title, "url": url, "text": body})
            finally:
                db.close()
        except sqlite3.Error as e:
            raise ToolError("the documentation cannot be opened") from e
        return Found("" if out else "nothing in the documentation has those words", out)
