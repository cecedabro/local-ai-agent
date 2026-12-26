"""Tests for the model switch (SPEC §17): coder / uncensored on one GPU. Run: make check"""
from __future__ import annotations

import json
import threading
import time

from test_contract import TOKEN
from test_unit_gateway import GatewayBase, app

KEY, LOOP = "scrum-key-123", "loop-key-123"
JOB = {"repo": "cecedabro/x"}


class SwitchTest(GatewayBase):
    def setUp(self) -> None:
        super().setUp()
        self.on_pc = "coder"
        test = self

        def do_get(h) -> None:                       # llama-server's own answer to "which model are you?"
            data = json.dumps({"data": [{"id": test.on_pc}]}).encode()
            h.send_response(200)
            h.send_header("Content-Length", str(len(data)))
            h.end_headers()
            h.wfile.write(data)
        self.fake.srv.RequestHandlerClass.do_GET = do_get

    def pc(self, loaded: str | None = "same", **kw: object) -> str:
        """One poll of the PC's switch service; returns what it is told to run."""
        if loaded != "same":
            self.on_pc = loaded or self.on_pc
        body = {"loaded": self.on_pc if loaded == "same" else loaded, "off": False, "failed": "", **kw}
        return json.loads(self.req("POST", "/api/model/agent", body, token=TOKEN)[2])["want"]

    def model(self) -> dict:
        return json.loads(self.req("GET", "/v1/model", token=KEY)[2])

    def pick(self, key: str = KEY) -> tuple[int, dict]:
        code, _, raw = self.req("POST", "/v1/model", {"model": "uncensored"}, token=key)
        return code, json.loads(raw)

    def ask(self, model: str, tag: str = "") -> tuple[int, dict]:
        code, _, raw = self.req("POST", "/v1/chat/completions", {"model": model, "tag": tag, "messages": []}, token=KEY)
        return code, json.loads(raw)

    def later(self, model: str, tag: str) -> tuple[threading.Thread, list]:
        got: list = []
        t = threading.Thread(target=lambda: got.append(self.ask(model, tag)), daemon=True)
        t.start()
        for _ in range(100):
            if any(r["client"] == "scrum-agent" for r in self.status()["gateway"]["waiting"]):
                break
            time.sleep(0.02)
        return t, got

    def load(self) -> None:
        self.pc()
        self.assertEqual(self.pick()[0], 202)
        self.assertEqual(self.pc(), "uncensored")
        self.pc(None)
        self.pc("uncensored")
        self.assertEqual((self.model()["model"], self.model()["state"]), ("uncensored", "ready"))

    def test_without_a_switch_service_nothing_changes(self) -> None:
        self.assertEqual(self.ask("coder")[0], 200)
        self.assertEqual(self.pick()[0], 409)
        code, out = self.ask("uncensored")
        self.assertEqual((code, out["error"]["type"]), (503, "model_unavailable"))
        self.assertEqual(self.model()["state"], "unavailable")

    def test_pick_load_ask_and_back_after_idle(self) -> None:
        self.pc()
        self.pick()
        self.assertEqual(self.model()["stage"], "stopping")
        self.pc(None)
        self.clock.t += 30
        st = self.model()
        self.assertEqual((st["state"], st["stage"], st["elapsed_s"], st["expected_s"]), ("switching", "loading", 30, 45))
        self.pc("uncensored")
        self.assertEqual(self.ask("uncensored", "u")[0], 200)
        self.clock.t += 3599
        self.assertEqual(self.pc(), "uncensored")
        self.clock.t += 2
        self.pc()
        self.assertEqual(self.pc(), "coder")
        self.pc("coder")
        self.assertEqual((self.model()["model"], self.model()["state"]), ("coder", "ready"))
        self.pick()
        self.assertEqual(self.model()["expected_s"], 30)          # learned from the last switch

    def test_a_running_answer_finishes_first(self) -> None:
        self.pc()
        self.fake.hold["slow"] = threading.Event()
        t = threading.Thread(target=self.ask, args=("coder", "slow"), daemon=True)
        t.start()
        while "slow" not in self.fake.order:
            time.sleep(0.02)
        self.pick()
        self.assertEqual(self.pc(), "coder")
        self.assertEqual(self.model()["state"], "waiting")
        self.fake.hold["slow"].set()
        t.join(5)
        self.assertEqual(self.pc(), "uncensored")

    def test_a_normal_question_brings_coder_back_and_never_reaches_the_other_model(self) -> None:
        self.load()
        self.ask("uncensored", "u")
        t, got = self.later("coder", "c")
        self.assertEqual(self.pc(), "coder")
        self.assertNotIn("c", self.fake.order)
        self.pc(None)
        self.assertNotIn("c", self.fake.order)
        self.pc("coder")
        t.join(5)
        self.assertEqual(got[0][0], 200)

    def test_whoever_waited_gets_a_minute(self) -> None:
        self.load()
        t, got = self.later("coder", "c")
        self.assertEqual(self.pc(), "uncensored")
        self.clock.t += 14
        self.pc()
        self.clock.t += 14
        self.pc()
        for _ in range(4):
            self.clock.t += 10
            want = self.pc()
        self.assertEqual(want, "coder")
        self.pc("coder")
        t.join(5)
        self.assertEqual(got[0][0], 200)

    def test_the_server_itself_is_asked_before_every_answer(self) -> None:
        self.pc()
        self.on_pc = "uncensored"                                # changed behind our back
        code, out = self.ask("coder", "c")
        self.assertEqual((code, out["error"]["type"]), (503, "model_switch"))
        self.assertNotIn("c", self.fake.order)

    def test_agent_jobs_go_first_and_never_run_on_uncensored(self) -> None:
        self.pc()
        self.req("POST", "/api/lease", {"action": "acquire", "run_id": "r", "repo": "x"}, token=TOKEN)
        code, st = self.pick()
        self.assertEqual((code, st["state"]), (409, "blocked"))
        self.assertEqual(self.ask("uncensored")[0], 503)
        self.req("POST", "/api/lease", {"action": "release", "run_id": "r", "repo": "x"}, token=TOKEN)
        self.load()
        self.req("POST", "/api/jobs", JOB, token=TOKEN)
        claim = json.loads(self.req("POST", "/api/jobs/claim", {"worker": "w"}, token=TOKEN)[2])
        self.assertEqual(claim, {"job": None, "hold": "uncensored model in use"})
        lease = json.loads(self.req("POST", "/api/lease", {"action": "acquire", "run_id": "r2", "repo": "x"}, token=TOKEN)[2])
        self.assertFalse(lease["granted"])

    def test_failure_goes_back_and_says_so(self) -> None:
        self.pc()
        t, got = self.later("uncensored", "u")
        self.assertEqual(self.pc(), "uncensored")
        self.assertEqual(self.pc(failed="secret/path missing"), "coder")
        t.join(5)
        self.assertEqual(got[0][0], 503)
        self.assertNotIn("secret", json.dumps(got[0][1]) + json.dumps(self.model()))
        self.assertEqual(self.ask("coder")[0], 200)

    def test_off_and_asleep(self) -> None:
        self.pc(None, off=True)
        self.assertEqual(self.model()["state"], "unavailable")
        self.load()
        self.pc(None, off=True)
        self.assertEqual(self.model()["model"], "coder")
        self.pc("coder")
        self.load()
        self.clock.t += 20                                       # the PC went to sleep
        self.assertEqual(self.ask("uncensored")[0], 503)

    def test_batch_clients_and_strangers(self) -> None:
        self.pc()
        self.assertEqual(self.pick(LOOP)[0], 403)
        self.assertEqual(self.pick("nope")[0], 401)
        self.assertEqual(self.req("POST", "/api/model/agent", {}, token=KEY)[0], 401)
        self.assertEqual(app.SPECIAL["uncensored"]["idle"], 3600)

    # four real loads on 25 December 2026: (MB read from disk, MB in memory) every 3 seconds
    LOADS = [
        [(0, 97), (2132, 2436), (4636, 5910), (7389, 9728), (11314, 14843), (17815, 17843), (23168, 19008),
         (23393, 11062), (23429, 10866), (23933, 10485), (24309, 10385)],
        [(0, 8), (604, 612), (1132, 1140), (1596, 1604), (2204, 2209), (3512, 2750), (3940, 3539), (5700,
         7629), (9648, 10071), (11810, 11102), (14770, 12312), (17961, 12273), (17961, 12273), (19367, 12408),
         (20422, 12775), (22913, 12185), (25404, 4892)],
        [(0, 76), (842, 1019), (2607, 3251), (9436, 8131), (16021, 12644), (18637, 13335), (20240, 14356),
         (20240, 14356), (20240, 14356), (20240, 14357), (20240, 14357), (20240, 14357), (20416, 6238),
         (22279, 6103)],
        [(0, 78), (944, 1025), (2641, 4071), (4963, 6113), (8751, 11722), (14229, 13306), (16737, 14495),
         (17932, 14502), (18105, 14493), (19339, 14900), (20343, 15353), (21668, 16020), (23064, 7264),
         (25995, 7022)],
    ]

    def feed(self, load: list, seconds: float = 3) -> list[dict]:
        """One whole load of the uncensored model, as the PC reports it; returns what the bar saw."""
        self.pc("coder")
        self.pick()
        seen = []
        for disk, rss in load:
            self.clock.t += seconds
            self.pc(None, mb=max(disk, rss), rss=rss)
            seen.append(self.model())
        self.clock.t += seconds
        self.pc("uncensored")
        self.assertEqual((self.model()["state"], self.model()["progress"]), ("ready", None))
        self.clock.t += 3700
        self.pc("uncensored")
        return seen

    def test_the_meters_of_the_pc(self) -> None:
        self.pc("coder")
        self.assertIsNone(self.model()["pc"])
        self.pick()
        good = {"gpu": 98, "vram": 11366, "vram_total": 12288, "watt": 325, "temp": 65, "read": 2400}
        self.pc(None, pc={**good, "name": "x", "gpu": 98})
        self.assertEqual(self.model()["pc"], good)
        self.clock.t += 7                                      # long ago: not of this moment
        self.assertIsNone(self.model()["pc"])
        for odd in ({"gpu": 101, "vram": -1, "watt": "9", "temp": True, "read": 1.5}, [], "x", None):
            self.pc(None, pc=odd)
            self.assertIsNone(self.model()["pc"], odd)

    def test_real_progress_follows_the_pc_not_the_clock(self) -> None:
        first = self.feed(self.LOADS[0])
        self.assertTrue(all(st["progress"] is None and st["mb"] is not None for st in first))    # no total yet
        for load in self.LOADS[1:]:
            seen = self.feed(load)
            got = [st["progress"] for st in seen]
            self.assertEqual(got, sorted(got))
            self.assertLessEqual(got[-1], 0.97)
            self.assertEqual((seen[0]["stage"], seen[-1]["stage"]), ("loading", "starting"))
            self.assertTrue(all(st["mb"] <= st["total_mb"] for st in seen))
            self.assertLess(max(b - a for a, b in zip(got, got[1:])), 0.35)                    # no big jumps

    def test_a_slower_load_is_shown_as_slower(self) -> None:
        self.feed(self.LOADS[1])
        reading = [i for i, st in enumerate(self.feed(self.LOADS[1])) if st["stage"] == "loading"]
        normal, slow = self.feed(self.LOADS[1]), self.feed(self.LOADS[1], 9)
        self.assertEqual([normal[i]["progress"] for i in reading], [slow[i]["progress"] for i in reading])

    def test_odd_or_missing_numbers_leave_the_estimate(self) -> None:
        self.feed(self.LOADS[0])
        self.pc("coder")
        self.pick()
        for bad in ("x", -5, True, None, 1e9, [1]):
            self.clock.t += 1
            self.pc(None, mb=bad, rss=5)
            self.pc(None, mb=5000, rss=bad)
            self.assertIsNone(self.model()["progress"])
        self.assertEqual(self.model()["state"], "switching")
