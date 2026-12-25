"""The reader: GET /tools gives the list, POST /call runs one tool. It holds the app keys, so the model never sees them."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .cluster import APPS, SA, Cluster, Kube, Prometheus
from .media import Arr, Media, Qbit
from .docs import Docs
from .files import Files
from .registry import Found, Tool, ToolError, check, clean, number, text
from .repos import Repos
from .web import Web

log = logging.getLogger("uvicorn.error")


def tool(
    run: Callable[..., str | Found], about: str, params: dict | None = None, required: tuple[str, ...] | None = None
) -> Tool:
    """Makes a tool from a function; it gets the name of that function. required: None means all parameters."""
    params = params or {}
    return Tool(run.__name__, about, params, tuple(params) if required is None else required, run)


def build_web(web: Web) -> dict[str, Tool]:
    """The tools of the web part."""
    return {
        t.name: t
        for t in [
            tool(
                web.web_search,
                "Search the internet and read the best pages. For things the documentation does not have: news, versions, errors of an app.",
                {"query": text("Search words. Never names, addresses or other private details from this home.")},
            ),
            tool(
                web.read_page,
                "Read more of a page that web_search found.",
                {"url": text("The address, exactly as web_search gave it."), "words": text("What to look for on the page.")},
            ),
        ]
    }


def build(cluster: Cluster, media: Media, repos: Repos, docs: Docs) -> dict[str, Tool]:
    """The tools of the reader. The descriptions are what the model reads to choose, so their words matter."""
    app = {"type": "string", "enum": list(APPS)}
    title = text("Title or a few words of it.")
    quality = {"type": "string", "enum": ["2160p", "1080p", "720p"], "description": "Only when the owner asks for it."}
    max_gb = number("Largest size in GB. Only when the owner asks for it.", 1, 200)
    repo = text("Name of the repo, such as homelab.")

    return {
        t.name: t
        for t in [
            tool(cluster.cluster_status, "Overall health: servers, apps with a problem, alerts, load and temperature."),
            tool(
                cluster.why_is_down,
                "Find out why one app is broken, slow or restarting: state, warnings, problems in its log.",
                {"app": app},
            ),
            tool(
                cluster.app_logs,
                "The last log lines of one app.",
                {"app": app, "lines": number("How many lines.", 1, 100), "words": text("Only lines with these words.")},
                ("app",),
            ),
            tool(
                cluster.app_commands,
                "The exact terminal commands for one app: watch it, follow its log, details, restart.",
                {"app": app},
            ),
            tool(
                cluster.recent_changes,
                "What was updated or changed in the cluster in the last hours.",
                {"hours": number("Hours back.", 1, 336)},
            ),
            tool(cluster.storage_status, "How full the disks and volumes are, and disk health."),
            tool(cluster.backup_status, "Age and result of the backups."),
            tool(
                media.download_status,
                "All torrents and downloads that are not finished: speed, and why each one is slow or stuck.",
            ),
            tool(
                media.torrent_details,
                "One torrent: speed, seeders, trackers, why it is slow, and if another release would help.",
                {"title": title},
            ),
            tool(
                media.find_movie_releases,
                "Search and compare other torrents for one film. Shows the best five. Downloads nothing.",
                {"title": title, "quality": quality, "max_gb": max_gb},
                ("title",),
            ),
            tool(
                media.find_episode_releases,
                "Search and compare other torrents for a series episode or a whole season. Downloads nothing.",
                {
                    "title": title,
                    "season": number("Season number.", 0, 99),
                    "episode": number("Leave out for a whole season.", 1, 2000),
                    "quality": quality,
                    "max_gb": max_gb,
                },
                ("title", "season"),
            ),
            tool(
                docs.search_docs,
                "Search the documentation of Kubernetes, k3s and Linux commands. Use it for how something works and for the right command.",
                {
                    "words": text("English search words, such as: drain node."),
                    "about": {"type": "string", "enum": ["kubernetes", "k3s", "linux"]},
                },
                ("words",),
            ),
            tool(repos.find_incident, "Search earlier problems and how they were solved.", {"words": text("A few key words.")}),
            tool(
                repos.list_files,
                "List a folder of a local repo.",
                {"repo": repo, "folder": text("Folder; leave out for the top.")},
                ("repo",),
            ),
            tool(
                repos.search_files,
                "Find lines in the files of a local repo.",
                {"repo": repo, "words": text("Words that must be on the line.")},
            ),
            tool(
                repos.read_file,
                "Read 120 lines of one file of a local repo.",
                {"repo": repo, "path": text("Path inside the repo."), "start_line": number("First line.", 1, 1_000_000)},
                ("repo", "path"),
            ),
        ]
    }


class Call(BaseModel):
    """One call of a tool, as the agent sends it."""

    name: str
    arguments: dict = {}


def run(tools: dict[str, Tool], call: Call) -> dict:
    """Runs a tool and always gives an answer: {"ok", "text"} and maybe "sources". All text is cleaned first."""
    tool = tools.get(call.name)
    if not tool:
        return {"ok": False, "text": "there is no such tool"}
    try:
        got = tool.run(**check(tool, call.arguments))
        if isinstance(got, Found):
            return {
                "ok": True,
                "text": clean(got.text),
                "sources": [
                    {"title": clean(s["title"], 160).replace("\n", " "), "url": s["url"], "text": clean(s["text"], 4500)}
                    for s in got.sources
                ],
            }
        return {"ok": True, "text": clean(got)}
    except ToolError as e:
        return {"ok": False, "text": clean(str(e), 500)}
    except Exception as e:  # noqa: BLE001  the model gets a short answer; the kind of error goes in our own log
        log.error("tool %s failed: %s", tool.name, type(e).__name__)
        return {"ok": False, "text": "this tool failed; the reason is in the reader's own log"}


def create_app(tools: dict[str, Tool], files: Files | None = None) -> FastAPI:
    """The small web service around the tools. Without `files` there is no /browse."""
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

    if files:

        @app.get("/browse")
        def browse(path: str = "") -> dict:
            try:
                return files.browse(path)
            except ToolError as e:
                raise HTTPException(404, str(e)) from e

    return app


def from_env() -> FastAPI:
    """The program as it runs in the cluster. ROLE=web makes it the web part, with other tools and without any key."""
    env = os.environ.get
    if env("ROLE") == "web":  # its own pod: internet, but no keys, no account and no repos
        return create_app(build_web(Web(env("SEARXNG_URL", "http://searxng.searxng.svc.cluster.local:8080"))))
    cluster = Cluster(
        Kube("https://kubernetes.default.svc", f"{SA}/token", f"{SA}/ca.crt"),
        Prometheus(env("PROMETHEUS_URL", "http://prometheus-server.monitoring")),
    )
    media = Media(
        Arr("Radarr", env("RADARR_URL", "http://radarr.media:7878"), env("RADARR_API_KEY", "")),
        Arr("Sonarr", env("SONARR_URL", "http://sonarr.media:8989"), env("SONARR_API_KEY", "")),
        Qbit(
            env("QBITTORRENT_URL", "http://qbittorrent.media:8080"), env("QBITTORRENT_USER", ""), env("QBITTORRENT_PASSWORD", "")
        ),
        cluster.tunnel,
    )
    repos, docs = Repos(env("REPOS", "/repos")), Docs(env("DOCS", "/docs/docs.db"))
    return create_app(build(cluster, media, repos, docs), Files(repos, docs))
