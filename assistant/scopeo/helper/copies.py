"""Downloads and other copies of one title. This part has the keys of Radarr, Sonarr and qBittorrent, and never sees the model or a chat.
Port 8080 (look) is for talk.py. Port 8081 (switch) is for Scopeo itself, with a key, after a person pressed the button.
Release names stay in here: strangers write them. Others only get quality, size, sharers and language, and an id made here."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from reader.media import Arr, Qbit
from reader.registry import ToolError
from reader.torrents import QUALITY, diagnose, same_release

log = logging.getLogger("uvicorn.error")
KEEP = 600  # seconds that the id of a copy stays valid
PER_DAY = 2  # switches for one title in 24 hours; Scopeo has its own limits per person
MAX_COPIES = 5
MAX_GB = 25


def quality(r: dict) -> str:
    """The quality of a release, such as 1080p."""
    name = str(r.get("quality", {}).get("quality", {}).get("name", ""))
    return next((q for q in QUALITY if q in name), "unknown")


@dataclass
class Copy:
    """Another copy that was offered. All of this stays here; the page and the model only get an id or a mark."""

    title: tuple[str, int]  # ("movie", tmdb id)
    arr: Arr
    guid: str
    indexer: int
    name: str
    code: str
    old: dict | None  # the row of the queue that it would replace
    made: float
    used: bool = False


@dataclass
class Copies:
    """known: the copies that were offered and are still valid. done: when a title was switched, for the daily limit."""

    radarr: Arr
    sonarr: Arr
    qbit: Qbit
    now: Callable[[], float] = time.time
    known: dict[str, Copy] = field(default_factory=dict)
    done: dict[tuple[str, int], list[float]] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    # ---- look
    def _title(self, kind: str, tmdb: int) -> tuple[Arr, dict]:
        """The film or series in Radarr or Sonarr. Raises "not_here" when it was never requested."""
        arr, path = (self.radarr, "/api/v3/movie") if kind == "movie" else (self.sonarr, "/api/v3/series")
        found = next((m for m in arr.get(path) if m.get("tmdbId") == tmdb), None)
        if not found:
            raise ToolError("not_here")
        return arr, found

    def _queue(self, arr: Arr, kind: str, item: dict) -> list[dict]:
        """One row for every torrent; a season pack is many rows in Sonarr."""
        key, rows = "movieId" if kind == "movie" else "seriesId", {}
        for q in arr.get("/api/v3/queue", pageSize=500).get("records", []):
            if q.get(key) == item["id"] and q.get("downloadId"):
                row = rows.setdefault(q["downloadId"].lower(), {**q, "episodes": set()})
                if q.get("episodeId"):
                    row["episodes"].add(q["episodeId"])
        return list(rows.values())

    def status(self, kind: str, tmdb: int) -> dict:
        """How the downloads of one title go. See why() for the reasons."""
        arr, item = self._title(kind, tmdb)
        rows, torrents = self._queue(arr, kind, item), {t["hash"].lower(): t for t in self.qbit.get("/api/v2/torrents/info")}
        transfer = self.qbit.get("/api/v2/transfer/info") if rows else {}
        out = []
        for row in rows:
            t = torrents.get(row["downloadId"].lower())
            if not t:
                continue
            _, helps = diagnose(t, transfer, self.now())
            eta = t.get("eta", 8640000)
            out.append(
                {
                    "percent": int(t.get("progress", 0) * 100),
                    "speed": int(t.get("dlspeed", 0)),
                    "sharers": max(0, t.get("num_seeds", 0)),
                    "sharers_listed": max(0, t.get("num_complete", 0), t.get("num_seeds", 0)),
                    "size": int(t.get("size", 0)),
                    "seconds_left": eta if 0 < eta < 8640000 else None,
                    "running": int(self.now() - t.get("added_on", self.now())),
                    "quality": quality(row),
                    "season": row.get("seasonNumber") if kind == "tv" else None,
                    "finished": t.get("progress", 0) >= 1,
                    "why": why(t, transfer, self.now()),
                    "other_copy_helps": helps,
                }
            )
        return {
            "downloads": out[:10],
            "in_library": bool(item.get("hasFile")) or (item.get("statistics") or {}).get("percentOfEpisodes", 0) >= 100,
        }

    def copies(self, kind: str, tmdb: int) -> dict:
        """Up to 5 other copies: allowed by the profile, in the same quality, never the one that is downloading now."""
        arr, item = self._title(kind, tmdb)
        old, found = self._releases(arr, kind, item)
        torrents = self.qbit.get("/api/v2/torrents/info")
        # Most sharers first. More than 30 makes no difference any more; then the smaller file is faster.
        found = sorted(found, key=lambda r: (-min(r.get("seeders") or 0, 30), r.get("size", 0)))
        best = [r for r in found if self._is_alternative(r, old, torrents)][:MAX_COPIES]
        with self.lock:
            self.known = {key: copy for key, copy in self.known.items() if self.now() - copy.made < KEEP}
            offered = [self._offer(r, (kind, tmdb), arr, old) for r in best]
        return {"copies": offered, "replaces": bool(old)}

    def _releases(self, arr: Arr, kind: str, item: dict) -> tuple[dict | None, list[dict]]:
        """(what is downloading now, everything the indexers have for the same film, season or episode)."""
        rows = self._queue(arr, kind, item)
        if kind == "movie":
            if item.get("hasFile"):
                raise ToolError("already_here")
            return rows[0] if rows else None, arr.get("/api/v3/release", movieId=item["id"])
        if len(rows) != 1:  # for a series we only know what to replace when one thing is downloading
            raise ToolError("more_downloads" if rows else "nothing_downloading")
        old = rows[0]
        if len(old["episodes"]) == 1:
            return old, arr.get("/api/v3/release", episodeId=old["episodeId"])
        season = arr.get("/api/v3/release", seriesId=item["id"], seasonNumber=old["seasonNumber"])
        return old, [r for r in season if r.get("fullSeason")]

    @staticmethod
    def _is_alternative(r: dict, old: dict | None, torrents: list[dict]) -> bool:
        """Whether this release may be offered instead of the one that is downloading now."""
        if r.get("protocol") != "torrent" or (r.get("seeders") or 0) < 1 or r.get("size", 0) > MAX_GB * 1e9:
            return False
        # While something is downloading, Radarr refuses every other release for that reason alone. Other reasons count.
        if any("release in queue" not in str(reason).lower() for reason in r.get("rejections", [])):
            return False
        if old:
            if quality(r) != quality(old):
                return False
            if same_release(r, str(old.get("title") or ""), str(old.get("downloadId") or "")):
                return False
        # Many indexers leave the hash out; then only the name counts, and qBittorrent refuses what still slips through.
        return not any(same_release(r, t.get("name", ""), t.get("hash", "")) for t in torrents)

    def _offer(self, r: dict, title: tuple[str, int], arr: Arr, old: dict | None) -> dict:
        """Remembers a copy under a new random id, and returns the part that others may know."""
        key = secrets.token_urlsafe(16)
        self.known[key] = Copy(
            title=title,
            arr=arr,
            guid=r["guid"],
            indexer=r["indexerId"],
            name=r["title"],
            code=str(r.get("infoHash") or "").lower(),
            old=old,
            made=self.now(),
        )
        return {
            "id": key,
            "quality": quality(r),
            "size": int(r.get("size", 0)),
            "sharers": int(r.get("seeders") or 0),
            "languages": [str(x.get("name", ""))[:20] for x in r.get("languages", [])[:3]],
        }

    # ---- switch
    def switch(self, key: str, kind: str, tmdb: int) -> dict:
        """First the new one, then away with the old one: when the new one is refused, the old one just goes on."""
        with self.lock:
            copy = self.known.get(key)
            if not copy or copy.used or copy.title != (kind, tmdb) or self.now() - copy.made >= KEEP:
                raise ToolError("copy_unknown")
            recent = [t for t in self.done.get(copy.title, []) if self.now() - t < 86400]
            if len(recent) >= PER_DAY:
                raise ToolError("too_often")
            copy.used = True
            self.done[copy.title] = recent + [self.now()]
        try:
            self._switch(copy, kind, tmdb)
        except ToolError:
            with self.lock:
                self.done[copy.title].pop()  # it changed nothing, so it does not count
            raise
        return {"ok": True}

    def _switch(self, copy: Copy, kind: str, tmdb: int) -> None:
        """The switch itself. Everything is looked up again first, because minutes may have passed since the copy was offered."""
        arr, item = self._title(kind, tmdb)
        rows, torrents = self._queue(arr, kind, item), self.qbit.get("/api/v2/torrents/info")
        old = copy.old and next((q for q in rows if q["downloadId"].lower() == copy.old["downloadId"].lower()), None)
        if bool(copy.old) != bool(old) or not copy.old and rows or item.get("hasFile"):
            raise ToolError("changed_meanwhile")
        if old and any(t["hash"].lower() == old["downloadId"].lower() and t.get("progress", 0) >= 1 for t in torrents):
            raise ToolError("already_here")
        if any(same_release({"title": copy.name, "infoHash": copy.code}, t["name"], t["hash"]) for t in torrents):
            raise ToolError("same_copy")
        try:
            res = arr.http.post("/api/v3/release", json={"guid": copy.guid, "indexerId": copy.indexer}, timeout=60)
        except httpx.HTTPError as e:
            log.warning("switch %s %d: no answer", kind, tmdb)
            raise ToolError("no_answer") from e
        if res.status_code >= 400:
            log.warning("switch %s %d: refused (%d)", kind, tmdb, res.status_code)
            raise ToolError("same_copy" if "failed to add torrent" in res.text.lower() else "refused")
        if old:
            try:
                arr.http.delete(
                    f"/api/v3/queue/{int(old['id'])}",
                    timeout=60,
                    params={"removeFromClient": "true", "blocklist": "true", "skipRedownload": "true"},
                ).raise_for_status()
            except httpx.HTTPError as e:  # both run now; the first that is ready wins, so this is no failure
                log.warning("switch %s %d: the old one could not be removed (%s)", kind, tmdb, type(e).__name__)
        log.info("switch %s %d: done", kind, tmdb)


def why(t: dict, transfer: dict, now: float) -> str:
    """One word for the reason. The sentence for it, in the person's language, is in talk.py."""
    state, down = t.get("state", ""), t.get("dlspeed", 0)
    linked, listed = t.get("num_seeds", 0), t.get("num_complete", 0)
    if t.get("progress", 0) >= 1:
        return "finished"
    if state in ("error", "missingFiles"):
        return "error"
    if state in ("stoppedDL", "pausedDL"):
        return "paused"
    if state == "queuedDL":
        return "in_line"
    if transfer.get("connection_status") == "disconnected":
        return "no_connection"
    if down >= 200_000:
        return "normal"
    if now - t.get("added_on", now) < 300:
        return "just_started"
    if linked == 0:
        return "nobody_shares" if listed <= 0 else "nobody_reached"
    return "few_sharers" if linked < 5 else "slow_sharers"
