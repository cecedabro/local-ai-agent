"""Downloads. qBittorrent, Radarr and Sonarr have no read-only keys, so this file is the lock: only the addresses below."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

from .registry import ToolError
from .torrents import DONE, describe, describe_release, diagnose, match, rank, same_release, speed

ARR_PATHS = {"/api/v3/queue", "/api/v3/movie", "/api/v3/series", "/api/v3/episode", "/api/v3/release", "/api/v3/health"}
QBIT_PATHS = {"/api/v2/torrents/info", "/api/v2/transfer/info", "/api/v2/torrents/trackers"}


class Arr:
    """Radarr (films) or Sonarr (series); their APIs are almost the same."""

    def __init__(self, name: str, url: str, key: str, transport: httpx.BaseTransport | None = None) -> None:
        self.name = name
        self.http = httpx.Client(base_url=url, headers={"X-Api-Key": key}, timeout=90, transport=transport)

    def get(self, path: str, **params: object) -> list | dict:
        if path not in ARR_PATHS:
            raise ToolError("not allowed")
        try:
            res = self.http.get(path, params=params)
            res.raise_for_status()
            return res.json()
        except (httpx.HTTPError, ValueError) as e:  # never the text of e: it can hold the address
            raise ToolError(f"{self.name} did not answer") from e


class Qbit:
    """qBittorrent, the program that downloads."""

    def __init__(self, url: str, user: str, password: str, transport: httpx.BaseTransport | None = None) -> None:
        self.login = {"username": user, "password": password}
        self.http = httpx.Client(base_url=url, headers={"Referer": url}, timeout=15, transport=transport)

    def get(self, path: str, **params: object) -> list | dict:
        """Signs in only when it has to: qBittorrent answers 403 when the session is over."""
        if path not in QBIT_PATHS:
            raise ToolError("not allowed")
        try:
            res = self.http.get(path, params=params)
            if res.status_code == 403:
                self.http.post("/api/v2/auth/login", data=self.login)
                res = self.http.get(path, params=params)
            res.raise_for_status()
            return res.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError("qBittorrent did not answer") from e


class Media:
    """The tools about downloads. tunnel: gives the traffic through the VPN, in bytes per second."""

    def __init__(
        self, radarr: Arr, sonarr: Arr, qbit: Qbit, tunnel: Callable[[], float | None], now: Callable[[], float] = time.time
    ) -> None:
        self.radarr, self.sonarr, self.qbit, self.tunnel, self.now = radarr, sonarr, qbit, tunnel, now

    def download_status(self) -> str:
        """All downloads that are not finished, the slowest first, and what Radarr and Sonarr complain about."""
        transfer, tunnel = self.qbit.get("/api/v2/transfer/info"), self.tunnel()
        torrents = self.qbit.get("/api/v2/torrents/info")
        busy = [t for t in torrents if t.get("state") not in DONE and t.get("progress", 0) < 1]
        # "firewalled" only means that nobody can call in, which is always so with this VPN; the model took it for a fault
        state = {
            "connected": "connected",
            "firewalled": "connected (others cannot connect to it, normal with this VPN)",
            "disconnected": "NOT CONNECTED",
        }.get(transfer.get("connection_status", ""), "unknown")
        out = [
            f"qBittorrent: {state}, downloading {speed(transfer.get('dl_info_speed', 0))}, "
            f"uploading {speed(transfer.get('up_info_speed', 0))}; through the VPN: "
            + ("not measured" if tunnel is None else speed(tunnel)),
            f"downloads not finished: {len(busy)}; finished: {len(torrents) - len(busy)}",
        ]
        busy.sort(key=lambda t: t.get("dlspeed", 0))
        for t in busy[:12]:
            why, other = diagnose(t, transfer, self.now(), tunnel)
            out.append(
                f"- {t.get('name', '?')[:100]}: {t.get('progress', 0):.0%}, {speed(t.get('dlspeed', 0))}; {why}"
                + ("; ANOTHER RELEASE WOULD HELP" if other else "")
            )
        for arr in (self.radarr, self.sonarr):
            try:
                queue = arr.get("/api/v3/queue", pageSize=100).get("records", [])
            except ToolError as e:
                out.append(str(e))
                continue
            stuck = [q for q in queue if q.get("trackedDownloadStatus") in ("warning", "error") or q.get("errorMessage")]
            out.append(f"{arr.name}: {len(queue)} in the queue, {len(stuck)} with a warning")
            for q in stuck[:5]:
                said = [m for s in q.get("statusMessages", []) for m in s.get("messages", [])] or [
                    q.get("errorMessage") or "no reason given"
                ]
                out.append(f"- {q.get('title', '?')[:100]}: {'; '.join(said)[:250]}")
        return "\n".join(out)

    def torrent_details(self, title: str) -> str:
        """Everything about one torrent, or a short answer for each when more than one matches."""
        found = match(title, self.qbit.get("/api/v2/torrents/info"), "name")
        if not found:
            return "no torrent with those words in its name"
        transfer, tunnel = self.qbit.get("/api/v2/transfer/info"), self.tunnel()
        out = [describe(t, transfer, self.now(), tunnel) for t in found[:4]]
        if len(found) == 1:
            said = [
                t
                for t in self.qbit.get("/api/v2/torrents/trackers", hash=found[0].get("hash", ""))
                if not t.get("url", "").startswith("** ")
            ]
            works = sum(t.get("status") == 2 for t in said)
            wrong = sorted({t.get("msg", "") for t in said if t.get("status") == 4 and t.get("msg")})
            # the tracker's address stays out: on private trackers it holds a personal key
            out.append(
                f"  trackers that work: {works} of {len(said)}" + (f"; they say: {'; '.join(wrong)[:200]}" if wrong else "")
            )
        elif len(found) > 4:
            out.append(f"[{len(found) - 4} more match]")
        return "\n".join(out)

    def find_movie_releases(self, title: str, quality: str = "", max_gb: int = 0) -> str:
        movie = self._one(self.radarr, "/api/v3/movie", title)
        found = self.radarr.get("/api/v3/release", movieId=movie["id"])
        return self._releases(
            f"{movie['title']} ({movie.get('year')})", found, quality, max_gb, self._now(self.radarr, "movieId", movie["id"])
        )

    def find_episode_releases(self, title: str, season: int, episode: int = 0, quality: str = "", max_gb: int = 0) -> str:
        """Without an episode number: whole-season releases."""
        show = self._one(self.sonarr, "/api/v3/series", title)
        if not episode:
            found = self.sonarr.get("/api/v3/release", seriesId=show["id"], seasonNumber=season)
            return self._releases(
                f"{show['title']}, season {season}",
                [r for r in found if r.get("fullSeason")],
                quality,
                max_gb,
                self._now(self.sonarr, "seriesId", show["id"]),
            )
        one = next(
            (
                e
                for e in self.sonarr.get("/api/v3/episode", seriesId=show["id"], seasonNumber=season)
                if e.get("episodeNumber") == episode
            ),
            None,
        )
        if not one:
            raise ToolError(f"Sonarr does not know that episode of {show['title']}")
        return self._releases(
            f"{show['title']} S{season:02d}E{episode:02d}",
            self.sonarr.get("/api/v3/release", episodeId=one["id"]),
            quality,
            max_gb,
            self._now(self.sonarr, "episodeId", one["id"]),
        )

    @staticmethod
    def _now(arr: Arr, key: str, value: int) -> list[dict]:
        """What is downloading for this film, series or episode at this moment."""
        return [q for q in arr.get("/api/v3/queue", pageSize=200).get("records", []) if q.get(key) == value]

    @staticmethod
    def _one(arr: Arr, path: str, title: str) -> dict:
        """The one title that matches, or an error that says which ones do."""
        items = [{**m, "with_year": f"{m.get('title')} {m.get('year')}"} for m in arr.get(path)]  # "Dune (2021)" is a title too
        found = match(title, items, "title", "originalTitle", "with_year")
        if not found:
            raise ToolError(f"{arr.name} does not have that title; it must be added first")
        if len(found) > 1:
            raise ToolError("more than one title matches: " + "; ".join(f"{m['title']} ({m.get('year')})" for m in found[:8]))
        return found[0]

    @staticmethod
    def _releases(what: str, found: list[dict], quality: str, max_gb: int, queue: list[dict]) -> str:
        """The five best releases as text, and which one is downloading now."""
        best = rank(found, quality, max_gb)
        refused = sum(bool(r.get("rejected")) for r in best)
        head = f"{what}: {len(found)} releases found, {len(best)} fit the wishes and have seeders, {refused} of those would be refused"
        names = list(dict.fromkeys(str(q.get("title", "?"))[:140] for q in queue))
        if names:
            head += (
                "\ndownloading now: "
                + "; ".join(names[:3])
                + '\n"release in queue" below only means that this one is already downloading; '
                "to switch to another, replace the download"
            )

        def current(r: dict) -> bool:
            return any(same_release(r, str(q.get("title") or ""), str(q.get("downloadId") or "")) for q in queue)

        return "\n".join([head] + [describe_release(n, r, current(r)) for n, r in enumerate(best[:5], 1)])
