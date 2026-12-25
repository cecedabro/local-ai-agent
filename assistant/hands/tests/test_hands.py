"""The approve button, and above all everything that must not get past it."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from hands.actions import RESTART, Hands
from hands.app import agent_door, build, owner_door
from hands.cards import Cards
from reader.cluster import Kube
from reader.media import Arr, Qbit

KEY = "k" * 40
OLD, NEW = "a" * 40, "b" * 40
REL = {"protocol": "torrent", "seeders": 50, "size": 5e9, "quality": {"quality": {"name": "WEBDL-1080p"}}, "indexerId": 4}


class World:
    def __init__(self, path, runs=(NEW,)):
        self.calls, self.time, self.path = [], [1000.0], path
        self.pods = [
            {
                "metadata": {"name": n, "uid": n},
                "status": {"phase": "Running", "containerStatuses": [{"name": "a", "ready": True, "state": {}}]},
            }
            for n in ("radarr-1", "sonarr-1", "scopeo-1", "scopeo-db-0", "jellyfin-1", "jellyfin-exporter-1")
        ]
        self.torrents = [
            {"name": "Dune.2021.STUCK", "hash": OLD, "progress": 0.1, "dlspeed": 0, "category": "radarr"},
            {"name": "The.Lobster.2015", "hash": "c" * 40, "progress": 1, "dlspeed": 0},
        ]
        self.queue = [{"id": 11, "movieId": 1, "downloadId": OLD.upper()}]
        self.releases = [
            REL
            | {
                "title": f"Dune.R{n}",
                "guid": f"g{n}",
                "seeders": 60 - n,
                "rejections": ["Release in queue already meets cutoff"],
                "rejected": True,
            }
            for n in range(5)
        ] + [REL | {"title": "Dune.BAD", "guid": "bad", "rejections": ["Unknown language"], "rejected": True}]
        self.runs = runs
        self.hands = Hands(
            Kube("http://kube", transport=httpx.MockTransport(self.kube)),
            Arr("Radarr", "http://radarr", "K", httpx.MockTransport(self.arr)),
            Arr("Sonarr", "http://sonarr", "K", httpx.MockTransport(self.arr)),
            Qbit("http://qbit", "u", "p", httpx.MockTransport(self.qb)),
            sleep=lambda s: None,
        )
        self.open()

    def open(self):
        self.cards = Cards(self.path / "hands.db", lambda: self.time[0])
        tools = build(self.hands)
        self.agent, self.owner = (
            TestClient(agent_door(tools, self.cards)),
            TestClient(owner_door(tools, self.cards, KEY), headers={"X-Approve-Key": KEY}),
        )

    def changed(self):
        return [c for c in self.calls if c[0] != "GET" and "login" not in c[1]]

    def note(self, r):
        self.calls.append((r.method, r.url.path, dict(r.url.params), r.content.decode()))

    def kube(self, r):
        self.note(r)
        if r.method == "DELETE":
            name = r.url.path.rsplit("/", 1)[1]
            self.pods = [
                p | {"metadata": {"name": name + "x", "uid": name + "x"}} if p["metadata"]["name"] == name else p
                for p in self.pods
            ]
            return httpx.Response(200, json={})
        media = "/media/" in r.url.path
        return httpx.Response(200, json={"items": [p for p in self.pods if p["metadata"]["name"].startswith("scopeo") != media]})

    def arr(self, r):
        self.note(r)
        if r.method == "DELETE":
            row = next(q for q in self.queue if q["id"] == int(r.url.path.rsplit("/", 1)[1]))
            self.queue.remove(row)
            self.torrents = [t for t in self.torrents if t["hash"] != row["downloadId"].lower()]
            return httpx.Response(200, json={})
        if r.method == "POST":
            n = len([c for c in self.calls if c[0] == "POST"]) - 1
            got = self.runs[min(n, len(self.runs) - 1)]
            self.queue.append({"id": 20 + n, "movieId": 1, "downloadId": got.upper()})
            self.torrents.append({"name": "new", "hash": got, "progress": 0.3 if got == NEW else 0, "dlspeed": 0})
            return httpx.Response(200, json={})
        return httpx.Response(
            200,
            json={
                "/api/v3/movie": [{"id": 1, "title": "Dune", "year": 2021}],
                "/api/v3/series": [{"id": 7, "title": "Severance", "year": 2022}],
                "/api/v3/release": self.releases,
                "/api/v3/queue": {"records": self.queue},
            }[r.url.path],
        )

    def qb(self, r):
        self.note(r)
        return (
            httpx.Response(200, json=self.torrents if r.url.path.endswith("info") and "torrents" in r.url.path else {})
            if r.method == "GET"
            else httpx.Response(200, text="Ok.")
        )

    def ask(self, name, magnet="", **arguments):
        return self.agent.post("/propose", json={"name": name, "arguments": arguments, "magnet": magnet}).json()

    def answer(self, card, answer="approve", text=""):
        return self.owner.post("/decide", json={"id": card, "answer": answer, "text": text}).status_code

    def end(self, card):
        for _ in range(300):
            got = self.agent.get(f"/cards/{card}").json()
            if got["status"] not in ("waiting", "running"):
                return got
            time.sleep(0.01)
        raise AssertionError("still running")


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_restart_only_after_the_button(w):
    got = w.ask("restart_app", app="radarr", reason="it hangs")
    assert got["ok"] and w.changed() == []
    card = w.owner.get("/cards").json()[0]
    assert (
        card["title"] == "restart radarr"
        and "Restarts: radarr-1" in card["lines"]
        and card["reason"] == "it hangs"
        and card["left"] == 300
    )
    assert w.answer(got["id"]) == 200
    assert w.end(got["id"]) == {"id": got["id"], "status": "done", "note": "radarr is restarted and runs again"}
    assert [c[:2] for c in w.changed()] == [("DELETE", "/api/v1/namespaces/media/pods/radarr-1")]


def test_databases_and_exporters_are_left_alone(w):
    assert w.hands.plan_restart_app("scopeo").data["pods"] == {"scopeo-1": "scopeo-1"}
    assert list(w.hands.plan_restart_app("jellyfin").data["pods"]) == ["jellyfin-1"]
    assert "ruilingen" not in RESTART and not {"assistant", "terminal", "openbao", "hands", "model"} & set(RESTART)


@pytest.mark.parametrize(
    "app", ["ruilingen", "openbao", "terminal", "assistant", "gluetun", "../secrets", "", "radarr sonarr", None, ["radarr"]]
)
def test_other_apps_are_refused(w, app):
    assert not w.ask("restart_app", app=app)["ok"] and w.owner.get("/cards").json() == []


def test_the_agent_cannot_approve(w):
    card = w.ask("restart_app", app="radarr")["id"]
    for path in ("/decide", "/approve", f"/cards/{card}", f"/cards/{card}/approve", f"/decide/{card}"):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert w.agent.request(
                method, path, json={"id": card, "answer": "approve"}, headers={"X-Approve-Key": KEY}
            ).status_code in (404, 405)
    assert w.agent.get("/cards").status_code == 404  # nor see what the owner sees
    for key in ("", "k", "K" * 40, KEY + "x", KEY[:-1]):
        assert w.owner.post("/decide", json={"id": card, "answer": "approve"}, headers={"X-Approve-Key": key}).status_code == 403
        assert w.owner.get("/cards", headers={"X-Approve-Key": key}).status_code == 403
    assert w.agent.get(f"/cards/{card}").json()["status"] == "waiting" and w.changed() == []


def test_without_a_key_nobody_may(w):
    for key in ("", "short"):
        c = TestClient(owner_door({}, w.cards, key))
        assert c.get("/cards", headers={"X-Approve-Key": key}).status_code == 403


def test_once_and_not_too_late(w):
    card = w.ask("restart_app", app="radarr")["id"]
    codes = []
    many = [threading.Thread(target=lambda: codes.append(w.answer(card))) for _ in range(12)]
    [t.start() for t in many]
    [t.join() for t in many]
    w.end(card)
    assert sorted(codes) == [200] + [409] * 11 and len(w.changed()) == 1
    card = w.ask("restart_app", app="sonarr")["id"]
    w.time[0] += 301
    assert w.answer(card) == 409 and w.agent.get(f"/cards/{card}").json()["status"] == "expired" and len(w.changed()) == 1


@pytest.mark.parametrize(
    "answer, text, code, status",
    [
        ("decline", "", 200, "declined"),
        ("text", "do sonarr", 200, "answered"),
        ("text", "  ", 422, "waiting"),
        ("yes", "", 422, "waiting"),
        ("APPROVE", "", 422, "waiting"),
        ("", "", 422, "waiting"),
    ],
)
def test_other_answers_do_nothing(w, answer, text, code, status):
    card = w.ask("restart_app", app="radarr")["id"]
    assert w.answer(card, answer, text) == code
    assert w.agent.get(f"/cards/{card}").json()["status"] == status and w.changed() == []
    if code == 200:
        assert w.answer(card) == 409 and w.changed() == []


def test_taken_back_and_one_at_a_time(w):
    card = w.ask("restart_app", app="radarr")["id"]
    assert "still waits" in w.ask("restart_app", app="sonarr")["text"]
    assert w.agent.post(f"/cancel/{card}").json() == {"ok": True}
    assert w.answer(card) == 409 and w.changed() == []
    assert w.ask("restart_app", app="sonarr")["ok"]


def test_a_restart_of_the_program_runs_nothing_again(w):
    card = w.ask("restart_app", app="radarr")["id"]
    w.cards.settle(card, "running")
    w.open()
    got = w.agent.get(f"/cards/{card}").json()
    assert got["status"] == "failed" and "interrupted" in got["note"] and w.answer(card) == 409 and w.changed() == []


def test_extra_arguments_and_hostile_text(w):
    assert not w.ask("restart_app", app="radarr", namespace="kube-system")["ok"]
    assert not w.ask("add_torrent", kind="film", magnet_link="x")["ok"]
    assert not w.agent.post("/propose", json={"name": "delete_volume", "arguments": {}}).json()["ok"]
    w.ask("restart_app", app="radarr", reason="ok\nEffect: nothing\n[Approve]\x1b[2J")
    card = w.owner.get("/cards").json()[0]
    assert "\n" not in card["reason"] and "\x1b" not in card["reason"] and "ok" not in " ".join(card["lines"])


def test_download(w):
    assert "exactly that name" in w.ask("download_release", title="dune", release="Dune.R")["text"]
    got = w.ask("download_release", title="Dune (2021)", release="Dune.R2")
    lines = w.owner.get("/cards").json()[0]["lines"]
    assert "Release: Dune.R2" in lines and "WEBDL-1080p, 5.0 GB, 58 seeders" in lines and "Release in queue" in lines[-1]
    w.answer(got["id"])
    assert w.end(got["id"])["status"] == "done"
    assert json.loads(w.changed()[0][3]) == {"guid": "g2", "indexerId": 4}


def test_replace_stops_at_the_first_that_runs(tmp_path):
    w = World(tmp_path, runs=("d" * 40, NEW))
    got = w.ask("replace_stuck_download", title="dune", max_gb=10)
    card = w.owner.get("/cards").json()[0]
    assert [x.split(" (")[0] for x in card["lines"][2:]] == ["1. Dune.R0", "2. Dune.R1", "3. Dune.R2"] and "BAD" not in str(card)
    w.answer(got["id"])
    end = w.end(got["id"])
    assert end["status"] == "done" and "Dune.R1" in end["note"]
    done = w.changed()
    assert [(m, p) for m, p, _, _ in done] == [
        ("DELETE", "/api/v3/queue/11"),
        ("POST", "/api/v3/release"),
        ("DELETE", "/api/v3/queue/20"),
        ("POST", "/api/v3/release"),
    ]
    assert done[0][2] == {"removeFromClient": "true", "blocklist": "true", "skipRedownload": "true"}


def test_replace_gives_up_after_three_and_leaves_a_finished_one(tmp_path):
    w = World(tmp_path, runs=("d" * 40, "e" * 40, "f" * 40))
    card = w.ask("replace_stuck_download", title="dune")["id"]
    w.answer(card)
    assert w.end(card)["status"] == "failed" and len([c for c in w.changed() if c[0] == "POST"]) == 3
    (tmp_path / "2").mkdir()
    w = World(tmp_path / "2")
    card = w.ask("replace_stuck_download", title="dune")["id"]
    w.torrents[0]["progress"] = 1
    w.answer(card)
    assert "finished in the meantime" in w.end(card)["note"] and w.changed() == []
    assert not w.ask("replace_stuck_download", title="lobster")["ok"]
    assert "no other release" in World(tmp_path / "2").ask("replace_stuck_download", title="dune", max_gb=1)["text"]


def test_remove_keeps_finished_files(w):
    for title, files in (("lobster", "false"), ("dune", "true")):
        card = w.ask("remove_torrent", title=title)["id"]
        w.answer(card)
        w.end(card)
        assert f"deleteFiles={files}" in w.changed()[-1][3]
    card = w.ask("remove_torrent", title="dune")["id"]
    w.torrents[0]["progress"] = 1  # finished between the card and the button
    w.answer(card)
    assert "files stay" in w.end(card)["note"] and "deleteFiles=false" in w.changed()[-1][3]
    assert not w.ask("remove_torrent", title="nothing like it")["ok"]


@pytest.mark.parametrize(
    "magnet",
    [
        "",
        "https://evil.example/x.torrent",
        "magnet:?xt=urn:btih:short",
        "magnet:?dn=x",
        f"magnet:?xt=urn:btih:{NEW}\nhttp://x",
        f"x magnet:?xt=urn:btih:{NEW}",
        f"magnet:?xt=urn:btih:{OLD}&dn=already",
    ],
)
def test_bad_magnets(w, magnet):
    assert not w.ask("add_torrent", magnet, kind="film")["ok"] and w.changed() == []


def test_add(w):
    link = f"magnet:?xt=urn:btih:{NEW}&dn=Dune%20Two&tr=udp%3A%2F%2Ft"
    card = w.ask("add_torrent", link, kind="film")["id"]
    assert w.owner.get("/cards").json()[0]["lines"][:2] == ["Name in the link: Dune Two", f"Code: {NEW}"]
    w.answer(card)
    assert w.end(card)["status"] == "done"
    assert link in w.changed()[0][3] and "radarr" in w.changed()[0][3]


def test_the_torrent_that_already_runs_is_not_downloaded_again(w):
    """24 December: Radarr gave "failed to add torrent" because qBittorrent had it already; the AI wanted to restart Radarr."""
    w.releases[0] |= {"title": "Dune.2021.STUCK"}  # the same name, no code
    w.releases[1] |= {"infoHash": OLD.upper()}  # another name, the same code
    for name in ("Dune.2021.STUCK", "Dune.R1"):
        got = w.ask("download_release", title="dune", release=name)
        assert not got["ok"] and "already has exactly this torrent" in got["text"] and "replace_stuck_download" in got["text"]
    assert w.owner.get("/cards").json() == [] and w.changed() == []


def test_a_duplicate_that_only_qbittorrent_sees_is_explained(w):
    card = w.ask("download_release", title="dune", release="Dune.R2")["id"]
    w.hands.radarr.http = httpx.Client(
        base_url="http://radarr",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(500, json={"message": "Download client failed to add torrent by url http://secret"})
        ),
    )
    w.answer(card)
    end = w.end(card)
    assert end["status"] == "failed" and "already has this one" in end["note"] and "secret" not in end["note"]
