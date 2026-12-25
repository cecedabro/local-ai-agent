import json
import subprocess

import httpx
import pytest

from reader.app import Call, build, create_app, run
from reader.cluster import APPS, Cluster, Kube, Prometheus, problems
from reader.docs import Docs
from reader.media import Arr, Media, Qbit
from reader.registry import ToolError, clean
from reader.repos import Repos

NOW = 1_800_000_000
seen: list[httpx.Request] = []


def answer(table):
    def handle(request):
        seen.append(request)
        got = table.get(request.url.path)
        if callable(got):
            got = got(request)
        if isinstance(got, httpx.Response):
            return got
        return (
            httpx.Response(404)
            if got is None
            else httpx.Response(200, text=got)
            if isinstance(got, str)
            else httpx.Response(200, json=got)
        )

    return httpx.MockTransport(handle)


def pod(name, ns="media", ready=True, **state):
    return {
        "metadata": {"name": name, "namespace": ns},
        "spec": {"nodeName": "n1", "containers": [{"name": "app"}]},
        "status": {
            "phase": "Running",
            "startTime": "2027-01-15T00:00:00Z",
            "containerStatuses": [
                {"name": "app", "ready": ready, "restartCount": 3, "state": state or {"running": {}}, "lastState": {}}
            ],
        },
    }


DUNE = {
    "name": "Dune.2021.1080p",
    "hash": "ab",
    "state": "stalledDL",
    "progress": 0.1,
    "dlspeed": 0,
    "num_seeds": 0,
    "num_complete": 0,
    "availability": 0,
    "added_on": NOW - 9000,
    "size": 9e9,
}
CRASHED = pod("sonarr-1", ready=False, waiting={"reason": "CrashLoopBackOff", "message": "back-off"})
KUBE = {
    "/api/v1/nodes": {
        "items": [{"metadata": {"name": "n1"}, "spec": {}, "status": {"conditions": [{"type": "Ready", "status": "True"}]}}]
    },
    "/api/v1/pods": {"items": [pod("radarr-1"), CRASHED]},
    "/api/v1/namespaces/media/pods": {"items": [pod("radarr-1"), CRASHED, pod("jellyfin-exporter-1"), pod("jellyfin-1")]},
    "/api/v1/namespaces/ruilingen/pods": {"items": [pod("backend-1", "ruilingen")]},
    "/api/v1/namespaces/ruilingen/events": {"items": []},
    "/api/v1/namespaces/media/events": {
        "items": [
            {
                "type": "Warning",
                "reason": "BackOff",
                "message": "restarting",
                "involvedObject": {"name": "sonarr-1"},
                "lastTimestamp": "2027-01-15T07:00:00Z",
            }
        ]
    },
    "/api/v1/namespaces/media/pods/sonarr-1/log": "2027-01-15T07:55:00.123Z all good\n2027-01-15T07:56:00.123Z ERROR database is locked apikey=0123456789abcdef\n",
    "/api/v1/namespaces/media/pods/radarr-1/log": "2027-01-14T07:55:00.1Z ERROR connection refused\n2027-01-15T07:56:00.1Z all good\n",
    "/api/v1/namespaces/ruilingen/pods/backend-1/log": "someone's private data",
}
ARR = {
    "/api/v3/movie": [{"id": 1, "title": "Dune", "year": 2021}, {"id": 2, "title": "Dune: Part Two", "year": 2024}],
    "/api/v3/series": [{"id": 7, "title": "Severance", "year": 2022}],
    "/api/v3/episode": [{"id": 70, "episodeNumber": 1}, {"id": 71, "episodeNumber": 2}],
    "/api/v3/release": [
        {"title": "R1", "protocol": "torrent", "seeders": 44, "size": 9e9, "quality": {"quality": {"name": "WEBDL-1080p"}}},
        {"title": "PACK", "protocol": "torrent", "seeders": 9, "size": 40e9, "fullSeason": True},
    ],
    "/api/v3/queue": {
        "records": [{"title": "Dune", "trackedDownloadStatus": "warning", "statusMessages": [{"messages": ["stalled"]}]}]
    },
}


@pytest.fixture
def repos(tmp_path):
    repo = tmp_path / "repos" / "homelab"
    (repo / "docs/incidents").mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "ignored.txt").write_text("hush")
    (repo / ".env").write_text("PASSWORD=hush")
    (repo / "server.key").write_text("hush")
    (repo / "readme.md").write_text("\n".join(f"line {n}" for n in range(1, 301)))
    (repo / "docs/incidents/2026-12-09-qbittorrent-no-traffic.md").write_text("# qBittorrent stalls\nThe tunnel was silent.")
    (repo / "docs/incidents/2026-12-12-cache-full.md").write_text("# Jellyfin cache full\nNot about torrents or a tunnel.")
    (tmp_path / "outside.txt").write_text("hush")
    (repo / "link.txt").symlink_to(tmp_path / "outside.txt")
    (repo / "folder").symlink_to(tmp_path)
    git("add", "-A", "-f")
    git("rm", "-q", "--cached", "ignored.txt")
    return Repos(str(tmp_path / "repos"))


def make(repos, qbit=None, prom=None):
    seen.clear()

    def measured(request):
        if request.url.params["query"].startswith("ALERTS"):
            return {"data": {"result": [{"metric": {"alertname": "VolumeAlmostFull", "namespace": "media"}, "value": [0, "1"]}]}}
        return {"data": {"result": [{"metric": {"node": "n1"}, "value": [0, "50000"]}]}}

    value = prom or measured
    cluster = Cluster(
        Kube("http://kube", transport=answer(KUBE)), Prometheus("http://prom", answer({"/api/v1/query": value})), lambda: NOW
    )
    table = {
        "/api/v2/torrents/info": [DUNE, DUNE | {"name": "Old", "state": "stalledUP", "progress": 1}],
        "/api/v2/transfer/info": {"connection_status": "connected", "dl_info_speed": 0},
        "/api/v2/torrents/trackers": [
            {"url": "** [DHT] **", "status": 2},
            {"url": "https://t.example/PERSONALKEY/announce", "status": 4, "msg": "unregistered"},
        ],
    }
    media = Media(
        Arr("Radarr", "http://radarr", "RADARRKEY", answer(ARR)),
        Arr("Sonarr", "http://sonarr", "SONARRKEY", answer(ARR)),
        Qbit("http://qbit", "u", "QBITPASS", answer(table | (qbit or {}))),
        cluster.tunnel,
        lambda: NOW,
    )
    return build(cluster, media, repos, Docs("/nowhere/docs.db"))


def ask(tools, name, **arguments):
    return run(tools, Call(name=name, arguments=arguments))


def test_every_tool_works_and_only_reads(repos):
    tools = make(repos)
    for name, arguments in [
        ("download_status", {}),
        ("torrent_details", {"title": "dune"}),
        ("find_movie_releases", {"title": "dune"}),
        ("find_episode_releases", {"title": "severance", "season": 1, "episode": 2}),
        ("find_episode_releases", {"title": "severance", "season": 1}),
        ("why_is_down", {"app": "sonarr"}),
        ("app_logs", {"app": "sonarr"}),
        ("cluster_status", {}),
        ("list_files", {"repo": "homelab"}),
        ("find_incident", {"words": "torrent tunnel"}),
        ("search_files", {"repo": "homelab", "words": "line 42"}),
        ("read_file", {"repo": "homelab", "path": "readme.md", "start_line": 200}),
    ]:
        got = ask(tools, name, **arguments)
        assert got["ok"], (name, got)
        for secret in ("RADARRKEY", "SONARRKEY", "QBITPASS", "PERSONALKEY", "0123456789abcdef", "hush"):
            assert secret not in got["text"], name
    assert {r.method for r in seen} == {"GET"}


def test_torrent_answers(repos):
    tools = make(repos)

    def asked():
        return dict([r for r in seen if r.url.path.endswith("/release")][-1].url.params)

    text = ask(tools, "download_status")["text"]
    assert "not finished: 1; finished: 1" in text and "ANOTHER RELEASE WOULD HELP" in text and "stalled" in text
    tools2 = make(repos, {"/api/v2/transfer/info": {"connection_status": "firewalled"}})
    assert "firewalled" not in ask(tools2, "download_status")["text"]
    text = ask(tools, "torrent_details", title="dune")["text"]
    assert "another release would help: yes" in text and "work: 0 of 1; they say: unregistered" in text
    text = ask(tools, "find_episode_releases", title="severance", season=1)["text"]
    assert "PACK" in text and "R1" not in text
    ask(tools, "find_episode_releases", title="severance", season=1, episode=2)
    assert asked() == {"episodeId": "71"}
    assert "must be added first" in ask(tools, "find_movie_releases", title="Alien")["text"]
    ask(tools, "find_movie_releases", title="Dune (2021)")  # the model likes to add the year
    assert asked() == {"movieId": "1"}
    ask(tools, "find_movie_releases", title="Dune Part Two (2024)")
    assert asked() == {"movieId": "2"}


def test_stuck_vpn_is_not_blamed_on_the_torrent(repos):
    tools = make(repos, prom=lambda r: {"data": {"result": [{"metric": {}, "value": [0, "3"]}]}})
    text = ask(tools, "torrent_details", title="dune")["text"]
    assert "probably stuck" in text and "would help: no" in text


def test_qbittorrent_login_only_when_asked(repos):
    state = {"in": False}

    def info(_):
        return [DUNE] if state["in"] else httpx.Response(403)

    def login(request):
        assert b"QBITPASS" in request.content
        state["in"] = True
        return "Ok."

    tools = make(repos, {"/api/v2/torrents/info": info, "/api/v2/auth/login": login})
    assert ask(tools, "torrent_details", title="dune")["ok"]
    assert [r.url.path for r in seen if r.method != "GET"] == ["/api/v2/auth/login"]


@pytest.mark.parametrize(
    "path", ["/api/v2/app/setPreferences", "/api/v2/app/preferences", "/api/v2/torrents/delete", "/api/v3/config/host"]
)
def test_other_addresses_are_closed(path):
    for client in (Qbit("http://q", "u", "p", answer({})), Arr("Radarr", "http://r", "k", answer({}))):
        with pytest.raises(ToolError, match="not allowed"):
            client.get(path)


def test_cluster_answers(repos):
    tools = make(repos)
    text = ask(tools, "why_is_down", app="sonarr")["text"]
    assert "CrashLoopBackOff" in text and "BackOff: restarting" in text and "database is locked" in text
    assert "command to restart it: kubectl -n media delete pod sonarr-1" in text
    assert "jellyfin-exporter" not in ask(tools, "why_is_down", app="jellyfin")["text"]
    text = ask(tools, "cluster_status")["text"]
    assert "servers ready: 1 of 1" in text and "apps with a problem: 1" in text and "media/sonarr-1" in text
    assert "alerts: 1\n  VolumeAlmostFull, media" in text


def test_old_errors_are_called_old(repos):
    tools = make(repos)
    text = ask(tools, "why_is_down", app="radarr")["text"]
    assert "no problem in the last hour" in text and "24 hours ago" in text and "probably solved" in text
    assert "4 minutes ago: ERROR database" in ask(tools, "why_is_down", app="sonarr")["text"]
    assert "5 minutes ago: all good" in ask(tools, "app_logs", app="sonarr")["text"]


def test_ruilingen_logs_stay_closed(repos):
    tools = make(repos)
    text = ask(tools, "why_is_down", app="ruilingen")["text"]
    assert "running and ready" in text and "closed" in text and "restart it" not in text
    assert not ask(tools, "app_logs", app="ruilingen")["ok"]
    assert not any(r.url.path.endswith("/log") for r in seen)


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("restart_app", {"app": "sonarr"}),
        ("app_logs", {"app": "openbao"}),
        ("app_logs", {}),
        ("app_logs", {"app": "sonarr", "lines": "many"}),
        ("cluster_status", {"extra": 1}),
        ("find_movie_releases", {"title": "x" * 500}),
        ("app_logs", {"app": ["sonarr"]}),
    ],
)
def test_refused_calls(repos, name, arguments):
    tools = make(repos)
    assert not ask(tools, name, **arguments)["ok"] and not seen


@pytest.mark.parametrize(
    "path",
    [
        "../../outside.txt",
        "link.txt",
        "folder/outside.txt",
        ".env",
        "server.key",
        "ignored.txt",
        ".git/config",
        "/etc/passwd",
        "homelab/../../outside.txt",
        "docs",
    ],
)
def test_closed_files(repos, path):
    tools = make(repos)
    got = ask(tools, "read_file", repo="homelab", path=path)
    assert not got["ok"] and "hush" not in got["text"]


def test_repo_names_and_git_settings(repos):
    tools = make(repos)
    for bad in ("..", ".", "/", "homelab/.."):
        assert not ask(tools, "list_files", repo=bad)["ok"]
    trap = repos.root / "trap"
    hook = repos.root / "homelab" / "hook.sh"
    hook.write_text(f"#!/bin/sh\ntouch {trap}\n")
    hook.chmod(0o755)
    subprocess.run(["git", "-C", str(repos.root / "homelab"), "config", "core.fsmonitor", str(hook)], check=True)
    assert ask(tools, "list_files", repo="homelab")["ok"] and not trap.exists()
    first = ask(tools, "find_incident", words="qbittorrent tunnel")["text"].splitlines()[0]
    assert "2026-12-09" in first


def test_clean():
    assert "s3cretvalue" not in clean('password: "s3cretvalue" x') and "abcdefghij" not in clean(
        "Authorization: Bearer abcdefghij"
    )
    assert "hunter22" not in clean("postgres://me:hunter22@db/x")
    assert clean("\x1b[31mred\x1b[0m\x07") == "red" and "cut off" in clean("x" * 9000)
    assert clean("the token expired; 3 tokens left") == "the token expired; 3 tokens left"


def test_pod_problems():
    assert problems(pod("a")) == "" and "not ready" in problems(pod("a", ready=False))
    done = pod("job-1", ready=False)
    done["status"]["phase"] = "Succeeded"
    assert problems(done) == ""


def test_web(repos):
    from fastapi.testclient import TestClient

    web = TestClient(create_app(make(repos)))
    listed = web.get("/tools").json()
    assert len(listed) == 16 and all(t["function"]["description"] for t in listed)
    assert len(json.dumps(listed)) < 9000  # it has to fit in the model's 8k context, with room to spare
    assert web.post("/call", json={"name": "cluster_status"}).json()["ok"]
    assert web.get("/docs").status_code == 404 and set(APPS)


def test_app_commands():
    p = {**pod("radarr-1"), "metadata": {"name": "radarr-1", "namespace": "media", "labels": {"app": "radarr"}}}
    table = {
        "/api/v1/namespaces/media/pods": {"items": [p, pod("jellyfin-1")]},
        "/api/v1/namespaces/ruilingen/pods": {"items": [pod("backend-1", "ruilingen")]},
    }
    c = Cluster(Kube("http://k", transport=answer(table)), Prometheus("http://p"), lambda: NOW)
    got = c.app_commands("radarr").splitlines()
    assert "kubectl -n media get pods -l app=radarr -w" in got and "kubectl -n media logs -f radarr-1" in got
    assert "kubectl -n media get pods -w" in c.app_commands("jellyfin").splitlines()
    assert "delete" not in c.app_commands("ruilingen") and "no running copies" in c.app_commands("sonarr")


def test_releases_say_which_one_is_downloading_now():
    """24 December: the AI did not know this and "switched" to the torrent that was already running."""
    from reader.media import Media

    rel = {
        "protocol": "torrent",
        "seeders": 30,
        "size": 2e9,
        "rejected": True,
        "rejections": ["Release in queue already meets cutoff"],
    }
    found = [rel | {"title": "Control [A]"}, rel | {"title": "Control -B", "infoHash": "AB12"}, rel | {"title": "Control [C]"}]
    text = Media._releases("Control (2007)", found, "", 0, [{"title": "Control [A]", "downloadId": "ab12"}])
    a, b, c = (text.split(f"\n{n}. ")[1].split(f"\n{n + 1}. ")[0] for n in (1, 2, 3))
    assert "downloading now: Control [A]\n" in text
    assert "DOWNLOADING NOW" in a and "DOWNLOADING NOW" in b and "DOWNLOADING NOW" not in c and "would be refused" in c
    assert "downloading now" not in Media._releases("Control (2007)", found, "", 0, []).lower()
