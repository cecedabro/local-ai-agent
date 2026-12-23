"""The reader: GET /tools gives the list, POST /call runs one tool. It holds the app keys, so the model never sees them."""
from __future__ import annotations

import logging
import os
from collections.abc import Callable

from fastapi import FastAPI
from pydantic import BaseModel

from .cluster import APPS, Cluster, Kube, Prometheus
from .media import Arr, Media, Qbit
from .registry import Tool, ToolError, check, clean
from .repos import Repos

log = logging.getLogger("uvicorn.error")
SA = "/var/run/secrets/kubernetes.io/serviceaccount"


def text(about: str) -> dict:
    return {"type": "string", "description": about}


def number(about: str, low: int, high: int) -> dict:
    return {"type": "integer", "description": about, "minimum": low, "maximum": high}


def build(cluster: Cluster, media: Media, repos: Repos) -> dict[str, Tool]:
    app = {"type": "string", "enum": list(APPS)}
    title = text("Title or a few words of it.")
    quality = {"type": "string", "enum": ["2160p", "1080p", "720p"], "description": "Only when the owner asks for it."}
    max_gb = number("Largest size in GB. Only when the owner asks for it.", 1, 200)
    repo = text("Name of the repo, such as homelab.")

    def tool(run: Callable[..., str], about: str, params: dict | None = None, required: tuple[str, ...] | None = None) -> Tool:
        params = params or {}
        return Tool(run.__name__, about, params, tuple(params) if required is None else required, run)

    return {t.name: t for t in [
        tool(cluster.cluster_status, "Overall health: servers, apps with a problem, alerts, load and temperature."),
        tool(cluster.why_is_down, "Find out why one app is broken, slow or restarting: state, warnings, problems in its log.", {"app": app}),
        tool(cluster.app_logs, "The last log lines of one app.",
             {"app": app, "lines": number("How many lines.", 1, 100), "words": text("Only lines with these words.")}, ("app",)),
        tool(cluster.recent_changes, "What was updated or changed in the cluster in the last hours.", {"hours": number("Hours back.", 1, 336)}),
        tool(cluster.storage_status, "How full the disks and volumes are, and disk health."),
        tool(cluster.backup_status, "Age and result of the backups."),
        tool(media.download_status, "All torrents and downloads that are not finished: speed, and why each one is slow or stuck."),
        tool(media.torrent_details, "One torrent: speed, seeders, trackers, why it is slow, and if another release would help.", {"title": title}),
        tool(media.find_movie_releases, "Search and compare other torrents for one film. Shows the best five. Downloads nothing.",
             {"title": title, "quality": quality, "max_gb": max_gb}, ("title",)),
        tool(media.find_episode_releases, "Search and compare other torrents for a series episode or a whole season. Downloads nothing.",
             {"title": title, "season": number("Season number.", 0, 99), "episode": number("Leave out for a whole season.", 1, 2000),
              "quality": quality, "max_gb": max_gb}, ("title", "season")),
        tool(repos.find_incident, "Search earlier problems and how they were solved.", {"words": text("A few key words.")}),
        tool(repos.list_files, "List a folder of a local repo.", {"repo": repo, "folder": text("Folder; leave out for the top.")}, ("repo",)),
        tool(repos.search_files, "Find lines in the files of a local repo.", {"repo": repo, "words": text("Words that must be on the line.")}),
        tool(repos.read_file, "Read 120 lines of one file of a local repo.",
             {"repo": repo, "path": text("Path inside the repo."), "start_line": number("First line.", 1, 1_000_000)}, ("repo", "path")),
    ]}


class Call(BaseModel):
    name: str
    arguments: dict = {}


def run(tools: dict[str, Tool], call: Call) -> dict:
    tool = tools.get(call.name)
    if not tool:
        return {"ok": False, "text": "there is no such tool"}
    try:
        return {"ok": True, "text": clean(tool.run(**check(tool, call.arguments)))}
    except ToolError as e:
        return {"ok": False, "text": clean(str(e), 500)}
    except Exception as e:  # noqa: BLE001  the model gets a short answer; the kind of error goes in our own log
        log.error("tool %s failed: %s", tool.name, type(e).__name__)
        return {"ok": False, "text": "this tool failed; the reason is in the reader's own log"}


def create_app(tools: dict[str, Tool]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/tools")
    def listed() -> list[dict]:
        return [t.schema() for t in tools.values()]

    @app.post("/call")
    def call(body: Call) -> dict:
        return run(tools, body)

    return app


def from_env() -> FastAPI:
    env = os.environ.get
    cluster = Cluster(Kube("https://kubernetes.default.svc", f"{SA}/token", f"{SA}/ca.crt"),
                      Prometheus(env("PROMETHEUS_URL", "http://prometheus-server.monitoring")))
    media = Media(Arr("Radarr", env("RADARR_URL", "http://radarr.media:7878"), env("RADARR_API_KEY", "")),
                  Arr("Sonarr", env("SONARR_URL", "http://sonarr.media:8989"), env("SONARR_API_KEY", "")),
                  Qbit(env("QBITTORRENT_URL", "http://qbittorrent.media:8080"), env("QBITTORRENT_USER", ""), env("QBITTORRENT_PASSWORD", "")),
                  cluster.tunnel)
    return create_app(build(cluster, media, Repos(env("REPOS", "/repos"))))
