"""What the assistant may change, after the owner's yes. Each action has a plan (what the card says, looked up now) and a run.
Code writes the card, never the model. An action does only what its card said."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import parse_qs

import httpx

from reader.cluster import APPS, NOT_THE_APP, Kube, problems
from reader.media import Arr, Qbit
from reader.registry import ToolError, clean
from reader.torrents import match, rank, same_release, size, speed

log = logging.getLogger("uvicorn.error")
RESTART = [a for a, (_, _, open_) in APPS.items() if open_]  # not Ruilingen, and never the assistant itself
NOTE = {
    "qbittorrent": "Downloads stop for about a minute; its VPN restarts with it.",
    "jellyfin": "Whoever is watching has to press play again.",
    "minecraft": "Players on all worlds are disconnected.",
    "nextcloud": "Nextcloud is away for a minute or two.",
}
TRIES = 3
MAGNET = re.compile(r"magnet:\?xt=urn:btih:([0-9a-fA-F]{40}|[A-Za-z2-7]{32})(?:&[^\s]*)?\Z")


@dataclass
class Plan:
    """What an action is going to do. The title and the lines are on the card; data is what run_<action> gets back later."""

    title: str  # "restart radarr"
    lines: list[str]  # what exactly will happen
    data: dict = field(default_factory=dict)  # for the run; never shown


class Hands:
    """For every action a plan_<name>, which looks things up and changes nothing, and a run_<name>, which does it. run only gets
    what the plan wrote down, so it cannot do more than the card said."""

    def __init__(self, kube: Kube, radarr: Arr, sonarr: Arr, qbit: Qbit, sleep: Callable[[float], None] = time.sleep) -> None:
        self.kube, self.radarr, self.sonarr, self.qbit, self.sleep = kube, radarr, sonarr, qbit, sleep

    # ---- restart_app
    def _pods(self, app: str) -> list[dict]:
        """The running copies of an app itself: no databases that belong to it, and no jobs."""
        namespace, start, _ = APPS[app]
        return [
            p
            for p in self.kube.items(f"/api/v1/namespaces/{namespace}/pods")
            if p["metadata"]["name"].startswith(start)
            and not p["metadata"]["name"].startswith(NOT_THE_APP)
            and "-db-" not in p["metadata"]["name"]
            and p.get("status", {}).get("phase") != "Succeeded"
            and not any(o.get("kind") == "Job" for o in p["metadata"].get("ownerReferences", []))
        ]

    def plan_restart_app(self, app: str) -> Plan:
        if app not in RESTART:
            raise ToolError(f"{app} may not be restarted from here")
        pods = {p["metadata"]["name"]: p["metadata"]["uid"] for p in self._pods(app)}
        if not pods:
            raise ToolError(f"{app} has no running copies, so there is nothing to restart")
        return Plan(
            f"restart {app}",
            [NOTE.get(app, f"{app} is away for about a minute."), "Restarts: " + ", ".join(pods)],
            {"app": app, "pods": pods},
        )

    def run_restart_app(self, data: dict, say: Callable[[str], None]) -> str:
        """Deletes the pods that were on the card. Kubernetes starts new ones, and we wait until those are healthy."""
        app, namespace = data["app"], APPS[data["app"]][0]
        for name in data["pods"]:
            self._delete_pod(namespace, name)
        say(f"stopped {app}, waiting for it to come back")
        for _ in range(36):
            self.sleep(5)
            fresh = [p for p in self._pods(app) if p["metadata"]["uid"] not in data["pods"].values()]
            if len(fresh) >= len(data["pods"]) and not any(problems(p) for p in fresh):
                return f"{app} is restarted and runs again"
        raise ToolError(f"{app} was stopped but is not healthy again after 3 minutes; look with why_is_down")

    def _delete_pod(self, namespace: str, name: str) -> None:
        try:
            res = self.kube.http.delete(f"/api/v1/namespaces/{namespace}/pods/{name}", headers=self.kube.head())
        except httpx.HTTPError as e:
            raise ToolError("the cluster did not answer") from e
        if res.status_code not in (200, 202, 404):
            raise ToolError(f"the cluster refused this ({res.status_code})")

    # ---- downloads
    def _arr(self, arr: Arr, method: str, path: str, **kw: object) -> None:
        """A request that changes something in Radarr or Sonarr, with their errors in words that help."""
        try:
            res = arr.http.request(method, path, **kw)
            if res.status_code >= 400 and "failed to add torrent" in res.text.lower():
                raise ToolError(
                    f"{arr.name} works, but qBittorrent did not take the torrent; most likely it already has this one. "
                    "Restarting an app does not help; choose another release"
                )
            res.raise_for_status()
        except httpx.HTTPError as e:
            raise ToolError(f"{arr.name} refused this or did not answer") from e

    def _releases(self, title: str, season: int | None, episode: int | None) -> tuple[Arr, str, list[dict]]:
        """(Radarr or Sonarr, the title in full, all releases it finds) for a film, a whole season or one episode."""
        path = "/api/v3/movie" if season is None else "/api/v3/series"
        arr = self.radarr if season is None else self.sonarr
        items = [{**m, "with_year": f"{m.get('title')} {m.get('year')}"} for m in arr.get(path)]
        found = match(title, items, "title", "originalTitle", "with_year")
        if len(found) != 1:
            raise ToolError(f"{arr.name} knows {len(found)} titles like that; use the exact title")
        it, name = found[0], f"{found[0]['title']} ({found[0].get('year')})"
        if season is None:
            return arr, name, arr.get("/api/v3/release", movieId=it["id"])
        if not episode:
            return (
                arr,
                f"{name}, season {season}",
                [r for r in arr.get("/api/v3/release", seriesId=it["id"], seasonNumber=season) if r.get("fullSeason")],
            )
        one = next(
            (e for e in arr.get("/api/v3/episode", seriesId=it["id"], seasonNumber=season) if e.get("episodeNumber") == episode),
            None,
        )
        if not one:
            raise ToolError("Sonarr does not know that episode")
        return arr, f"{name} S{season:02d}E{episode:02d}", arr.get("/api/v3/release", episodeId=one["id"])

    def plan_download_release(self, title: str, release: str, season: int | None = None, episode: int | None = None) -> Plan:
        """One release that the model picked by name. Refused when it does not exist now or when qBittorrent already has it."""
        arr, name, found = self._releases(title, season, episode)
        pick = [r for r in found if r.get("title", "").strip() == release.strip() and r.get("protocol") == "torrent"]
        if not pick:
            raise ToolError("there is no release with exactly that name now; search again and copy the name")
        r = max(pick, key=lambda x: x.get("seeders") or 0)
        have = next(
            (t for t in self.qbit.get("/api/v2/torrents/info") if any(same_release(x, t["name"], t["hash"]) for x in pick)), None
        )
        if have:
            raise ToolError(
                f"qBittorrent already has exactly this torrent ({have.get('progress', 0):.0%} done), so downloading it again changes nothing. "
                "If it is slow, use replace_stuck_download, which picks other releases"
            )
        lines = [f"For: {name}", f"Release: {r['title']}", self._facts(r)]
        if r.get("rejected"):
            lines.append(f"{arr.name} would not pick this itself: " + "; ".join(map(str, r.get("rejections", [])[:3])))
        return Plan(
            f"download a torrent for {name}",
            lines,
            {"arr": arr.name, "guid": r["guid"], "indexerId": r["indexerId"], "title": r["title"]},
        )

    @staticmethod
    def _facts(r: dict) -> str:
        """Quality, size and seeders of a release, for on a card."""
        return f"{r.get('quality', {}).get('quality', {}).get('name', '?')}, {size(r.get('size', 0))}, {r.get('seeders') or 0} seeders"

    def _by_name(self, name: str) -> Arr:
        return {"Radarr": self.radarr, "Sonarr": self.sonarr}[name]

    def run_download_release(self, data: dict, say: Callable[[str], None]) -> str:
        arr = self._by_name(data["arr"])
        self._arr(arr, "POST", "/api/v3/release", json={"guid": data["guid"], "indexerId": data["indexerId"]}, timeout=60)
        return f"{arr.name} sent it to qBittorrent: {data['title']}"

    def plan_replace_stuck_download(self, title: str, max_gb: int = 20) -> Plan:
        """Finds the stuck torrent, who asked for it (Radarr or Sonarr), and up to TRIES other releases to try."""
        busy = [t for t in self.qbit.get("/api/v2/torrents/info") if t.get("progress", 0) < 1]
        found = match(title, busy, "name")
        if len(found) != 1:
            raise ToolError(
                f"{len(found)} unfinished torrents match" + (": " + "; ".join(t["name"][:80] for t in found[:5]) if found else "")
            )
        old = found[0]
        for arr in (self.radarr, self.sonarr):
            row = next(
                (
                    q
                    for q in arr.get("/api/v3/queue", pageSize=200).get("records", [])
                    if str(q.get("downloadId", "")).lower() == old["hash"].lower()
                ),
                None,
            )
            if row:
                break
        else:
            raise ToolError("Radarr and Sonarr do not know this torrent, so they cannot replace it; it can only be removed")
        key = "movieId" if arr is self.radarr else "episodeId"
        others = []
        for r in arr.get("/api/v3/release", **{key: row[key]}):
            # the stuck one is still in the queue, and that alone makes them refuse every other release
            left = [x for x in r.get("rejections", []) if "release in queue" not in str(x).lower()]
            if not left and r.get("title") != old["name"] and str(r.get("infoHash") or "-").lower() != old["hash"].lower():
                others.append({**r, "rejected": False})
        best = rank(others, "", max_gb)[:TRIES]
        if not best:
            raise ToolError(f"{arr.name} finds no other release with seeders that it accepts, up to {max_gb} GB")
        lines = [
            f"Removes: {old['name']} ({old.get('progress', 0):.0%} done, that part is lost; it will not be picked again)",
            "Then tries these, one at a time, and stops at the first that runs:",
        ]
        lines += [f"{n}. {r['title']} ({self._facts(r)})" for n, r in enumerate(best, 1)]
        return Plan(
            f"replace the stuck download {old['name'][:80]}",
            lines,
            {
                "arr": arr.name,
                "queue": row["id"],
                "hash": old["hash"],
                "key": key,
                "id": row[key],
                "tries": [{"guid": r["guid"], "indexerId": r["indexerId"], "title": r["title"]} for r in best],
            },
        )

    def _drop(self, arr: Arr, queue: int) -> None:
        """Removes a download with its files, and tells Radarr or Sonarr not to pick that release again."""
        self._arr(
            arr,
            "DELETE",
            f"/api/v3/queue/{int(queue)}",
            params={"removeFromClient": "true", "blocklist": "true", "skipRedownload": "true"},
        )

    def run_replace_stuck_download(self, data: dict, say: Callable[[str], None]) -> str:
        """Removes the old one, then tries the releases one at a time. A release counts as running at 2% or 100 kB/s."""
        arr = self._by_name(data["arr"])
        now = next((t for t in self.qbit.get("/api/v2/torrents/info") if t["hash"] == data["hash"]), None)
        if now and now.get("progress", 0) >= 1:
            return "the old one finished in the meantime, so nothing was replaced"
        self._drop(arr, data["queue"])
        for n, r in enumerate(data["tries"], 1):
            say(f"try {n} of {len(data['tries'])}: {r['title']}")
            try:
                self._arr(arr, "POST", "/api/v3/release", json={"guid": r["guid"], "indexerId": r["indexerId"]}, timeout=60)
            except ToolError as e:
                log.warning("try %d: %s", n, e)
                continue
            row = None
            for _ in range(16):  # 4 minutes
                self.sleep(15)
                row = next(
                    (
                        q
                        for q in arr.get("/api/v3/queue", pageSize=200).get("records", [])
                        if q.get(data["key"]) == data["id"] and str(q.get("downloadId", "")).lower() != data["hash"].lower()
                    ),
                    row,
                )
                t = next(
                    (
                        t
                        for t in self.qbit.get("/api/v2/torrents/info")
                        if row and t["hash"].lower() == str(row.get("downloadId", "")).lower()
                    ),
                    None,
                )
                if t and (t.get("progress", 0) >= 0.02 or t.get("dlspeed", 0) >= 100_000):
                    return f"it runs now ({t['progress']:.0%}, {speed(t.get('dlspeed', 0))}): {r['title']}"
            if n < len(data["tries"]) and row:  # the last one stays: it may still find seeders
                self._drop(arr, row["id"])
        raise ToolError("none of them got going within 4 minutes; the last one is still in qBittorrent")

    # ---- torrents
    def plan_remove_torrent(self, title: str) -> Plan:
        """One torrent. Files of a finished one always stay, because the library may use them."""
        found = match(title, self.qbit.get("/api/v2/torrents/info"), "name")
        if len(found) != 1:
            raise ToolError(
                f"{len(found)} torrents match" + (": " + "; ".join(t["name"][:80] for t in found[:6]) if found else "")
            )
        t = found[0]
        done = t.get("progress", 0) >= 1
        return Plan(
            "remove a torrent",
            [
                f"Torrent: {t['name']}",
                "It is finished. Its files stay; it only stops sharing."
                if done
                else f"It is at {t.get('progress', 0):.0%}. The unfinished files are deleted too.",
            ],
            {"hash": t["hash"], "name": t["name"], "files": not done},
        )

    def run_remove_torrent(self, data: dict, say: Callable[[str], None]) -> str:
        now = next((t for t in self.qbit.get("/api/v2/torrents/info") if t["hash"] == data["hash"]), None)
        if not now:
            return "it was already gone"
        files = data["files"] and now.get("progress", 0) < 1  # finished in the meantime: keep the files
        self._qbit("/api/v2/torrents/delete", data={"hashes": data["hash"], "deleteFiles": "true" if files else "false"})
        return "removed" + (", with its unfinished files" if files else "; its files stay") + f": {data['name']}"

    def plan_add_torrent(self, kind: str, magnet: str = "") -> Plan:
        """The magnet comes from the owner's own message (the agent's code takes it from there), never from the model."""
        m = MAGNET.match(magnet.strip()) if len(magnet) < 5000 else None
        if not m:
            raise ToolError("the owner has to paste a magnet link in the chat first; other links are not accepted")
        name = clean((parse_qs(magnet.strip()[8:]).get("dn") or ["no name in the link"])[0], 160).replace("\n", " ")
        if any(t["hash"].lower() == m[1].lower() for t in self.qbit.get("/api/v2/torrents/info")):
            raise ToolError("qBittorrent already has this torrent")
        after = {
            "film": "Radarr puts it in the library, if it has this film.",
            "series": "Sonarr puts it in the library, if it has this series.",
            "other": "It is only downloaded, not put in the library.",
        }[kind]
        return Plan(
            "add the torrent you pasted",
            [f"Name in the link: {name}", f"Code: {m[1].lower()}", after],
            {"magnet": magnet.strip(), "category": {"film": "radarr", "series": "tv-sonarr", "other": ""}[kind], "name": name},
        )

    def run_add_torrent(self, data: dict, say: Callable[[str], None]) -> str:
        self._qbit("/api/v2/torrents/add", files={"urls": (None, data["magnet"]), "category": (None, data["category"])})
        return f"added to qBittorrent: {data['name']}"

    def _qbit(self, path: str, **kw: object) -> None:
        """A request that changes something in qBittorrent. It answers "Fails." with status 200 when it refuses."""
        self.qbit.get("/api/v2/transfer/info")  # signs in when needed
        try:
            res = self.qbit.http.post(path, **kw)
            res.raise_for_status()
        except httpx.HTTPError as e:
            raise ToolError("qBittorrent refused this or did not answer") from e
        if res.text.strip() == "Fails.":
            raise ToolError("qBittorrent refused this")
