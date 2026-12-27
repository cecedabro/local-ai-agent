"""Tests for images (SPEC §19): the third model, and the narrow road to the image engine. Run: make check"""
from __future__ import annotations

import base64
import json
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from test_contract import TOKEN, Base, app

DEW, OTHER, SCRIPT = "dew-key-123", "scrum-key-123", "script-key-123"
KEYS = {DEW: ("dewdrop", "interactive"), OTHER: ("scrum-agent", "interactive"), SCRIPT: ("pictures", "batch")}
JOB = {"prompt": "SECRET-WORDS bread and cheese", "width": 1024, "height": 768, "seed": 7, "steps": 8,
       "model": {"recipe": "z-image-turbo", "files": {"diffusion_model": "diffusion_models/z.safetensors"}}}

VIDEO = {**{k: v for k, v in JOB.items() if k != "steps"}, "width": 832, "height": 480, "frames": 81, "fps": 16, "steps": 4, "high_steps": 2, "shift": 5, "sigmas": [1, 0.5, 0],
         "loras": [{"file": "low.safetensors", "strength": 1}, {"file": "high.safetensors", "strength": 1, "high": True}]}


class FakePC:
    """llama-server and the image engine in one: `runs` says which of the two answers."""

    def __init__(self) -> None:
        self.runs, self.jobs, self.cancelled, self.polls = "coder", [], [], 0
        self.answer = lambda n: {"status": "completed", "result": {"images": [{"index": 0, "b64_json": "UE5H"}]}} if n > 2 else \
            {"status": "generating", "progress": {"stage": "sampling", "pass": 1, "completed": n, "total": 8}}
        outer = self

        class H(BaseHTTPRequestHandler):
            def say(self, code: int, obj: dict) -> None:
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path in ("/sdcpp/v1/img_gen", "/sdcpp/v1/vid_gen"):
                    outer.path = self.path
                    outer.jobs.append(body)
                    return self.say(202, {"id": "job_1", "status": "queued"})
                if self.path.endswith("/cancel"):
                    outer.cancelled.append(self.path)
                    outer.answer = lambda n: {"status": "cancelled"}
                    return self.say(200, {"cancel_requested": True})
                return self.say(200, {"choices": [{"message": {"content": "hi"}}]})

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/v1/models":
                    return self.say(200, {"data": [{"id": "sd-cpp-local" if outer.runs == "image" else outer.runs}]})
                if self.path.startswith("/sdcpp/v1/jobs/"):
                    outer.polls += 1
                    return self.say(200, outer.answer(outer.polls))
                return self.say(401 if outer.runs == "image" else 200, {})

            def log_message(self, *_: object) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/v1"


class ImageTest(Base):
    def setUp(self) -> None:
        super().setUp()
        self.fake = FakePC()
        self.addCleanup(self.fake.srv.server_close)
        self.addCleanup(self.fake.srv.shutdown)
        self.stop()
        srv = app.make_server("127.0.0.1", 0, db_path=self.db, token=TOKEN, llama_url=self.fake.url, clock=self.clock, gateway_clients=KEYS)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.servers.append(srv)
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def pc(self, loaded: str | None, **kw: object) -> str:
        if loaded:
            self.fake.runs = loaded
        body = {"loaded": loaded, "off": False, "failed": "", "models": ["coder", "uncensored", "image"], **kw}
        return json.loads(self.req("POST", "/api/model/agent", body, token=TOKEN)[2])["want"]

    def model(self, about: str = "image") -> dict:
        return json.loads(self.req("GET", f"/v1/model?model={about}", token=DEW)[2])

    def pick(self, model: str = "image", key: str = DEW) -> int:
        return self.req("POST", "/v1/model", {"model": model}, token=key)[0]

    def load(self) -> None:
        self.pc("coder")
        self.assertEqual(self.pick(), 202)
        self.assertEqual(self.pc("coder"), "image")
        self.pc(None)
        self.pc("image")

    def draw(self, job: dict | None = None, key: str = DEW) -> tuple[int, list[dict]]:
        code, _, raw = self.req("POST", "/v1/images", job or JOB, token=key)
        text = raw.decode() if isinstance(raw, bytes) else raw
        return code, [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")] or [json.loads(text)]

    def test_load_draw_and_back(self) -> None:
        self.load()
        self.assertEqual((self.model()["model"], self.model()["state"]), ("image", "ready"))
        code, seen = self.draw()
        self.assertEqual(code, 200)
        self.assertEqual(seen[0], {"stage": "sampling", "pass": 1, "at": 1, "of": 8, "pc": None})
        self.assertEqual(seen[-2:], [{"image": 0, "of": 1, "png": "UE5H"}, {"done": True}])
        self.clock.t += 590
        self.assertEqual(self.pc("image"), "image")
        self.clock.t += 14
        self.assertEqual(self.pc("image"), "coder")                   # ten minutes without an image

    def test_the_engine_gets_only_known_fields(self) -> None:
        self.load()
        self.draw({**JOB, "loras": [{"file": "aelst.safetensors", "strength": 0.8}], "count": 2})
        job = self.fake.jobs[0]
        self.assertEqual(job["embed_image_metadata"], False)
        self.assertEqual((job["batch_count"], job["lora"]), (2, [{"path": "aelst.safetensors", "multiplier": 0.8}]))
        self.assertEqual(set(job), {"prompt", "width", "height", "seed", "batch_count", "sample_params", "embed_image_metadata",
                                    "output_format", "preview", "model", "lora"})

    def test_a_video(self) -> None:
        self.load()
        self.fake.answer = lambda n: {"status": "completed", "result": {"output_format": "mp4", "b64_json": "UE5H"}} if n > 2 else {"status": "generating"}
        code, _, raw = self.req("POST", "/v1/videos", VIDEO, token=DEW)
        text = raw.decode() if isinstance(raw, bytes) else raw
        seen = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
        self.assertEqual((code, seen[-2:]), (200, [{"image": 0, "of": 1, "mp4": "UE5H"}, {"done": True}]))
        job = self.fake.jobs[0]
        self.assertEqual(self.fake.path, "/sdcpp/v1/vid_gen")
        self.assertEqual((job["video_frames"], job["fps"], job["output_format"], job["preview"]), (81, 16, "mp4", "none"))
        self.assertEqual(job["sample_params"], {"sample_steps": 4, "guidance": {"txt_cfg": 1.0}, "flow_shift": 5.0, "custom_sigmas": [1.0, 0.5, 0.0]})
        self.assertEqual(job["high_noise_sample_params"], {"sample_steps": 2, "guidance": {"txt_cfg": 1.0}, "flow_shift": 5.0})
        self.assertEqual(job["lora"], [{"path": "low.safetensors", "multiplier": 1.0}, {"path": "high.safetensors", "multiplier": 1.0, "is_high_noise": True}])
        self.assertNotIn("batch_count", job)
        self.assertEqual(job["vae_tiling_params"], {"enabled": True, "temporal_tiling": True})

    def test_videos_that_are_refused(self) -> None:
        self.load()
        for wrong in ({"frames": 5000}, {"frames": None}, {"fps": 0}, {"count": 2}, {"photo": "x"}, {"init_image": "x"}, {"control_video": "/etc/passwd"}, {"output_format": "avi"},
                      {"shift": "5"}, {"high_steps": 0}, {"sigmas": "1"}, {"sigmas": [2]}, {"sigmas": [0.5] * 99}, {"loras": [{"file": "a", "strength": 1, "high": "yes"}]}):
            self.assertEqual(self.req("POST", "/v1/videos", {**VIDEO, **wrong}, token=DEW)[0], 400, wrong)
        self.assertEqual(self.req("POST", "/v1/videos", VIDEO, token=OTHER)[0], 403)
        self.assertEqual(self.draw({**JOB, "frames": 81})[0], 400)
        self.assertEqual(self.draw({**JOB, "loras": [{"file": "a", "strength": 1, "high": True}]})[0], 400)
        self.assertEqual(self.fake.jobs, [])

    def test_everything_else_is_refused_before_it_waits(self) -> None:
        self.load()
        file = lambda f: {"model": {"recipe": "x", "files": {"vae": f}}}  # noqa: E731
        for wrong in ({"init_image": "x"}, {"ref_images": []}, {"width": 1000}, {"width": 4096}, {"steps": 500}, {"seed": -1}, {"prompt": " "},
                      {"count": 9}, {"cfg": "1"}, {"seed": True}, file("/etc/passwd"), file("../x"), file("a/../../x"), file("a//b"), file(5),
                      {"loras": [{"file": "/x", "strength": 1}]}, {"loras": [{"file": "x", "strength": 9}]}, {"model": {"recipe": "x"}}):
            self.assertEqual(self.draw({**JOB, **wrong})[0], 400, wrong)
        self.assertEqual(self.fake.jobs, [])

    def test_only_dewdrop(self) -> None:
        self.pc("coder")
        self.assertEqual(self.draw(key=OTHER)[0], 403)
        self.assertEqual(self.pick(key=OTHER), 403)
        self.assertEqual(self.pick("uncensored", OTHER), 202)
        self.assertEqual(self.pick("nonsense"), 400)

    def test_the_picture_service_waits_for_the_model_and_lets_people_go_first(self) -> None:
        """chat/SPEC.md §25: a batch client that may draw. It asks for no model itself; its job does."""
        self.pc("coder")
        self.assertEqual(self.pick(key=SCRIPT), 403)
        self.fake.answer = lambda n: {"status": "generating", "progress": {"stage": "sampling", "completed": 1, "total": 8}}
        got: list = []

        def go(name: str, key: str) -> None:
            t = threading.Thread(target=lambda: got.append((name, self.draw(key=key)[0])), daemon=True)
            t.start()
            self.addCleanup(t.join, 10)

        def until(count: int, what: str) -> None:
            for _ in range(200):
                if len(self.status()["gateway"][what]) == count:
                    return
                time.sleep(0.02)
            self.fail(f"never {count} {what}")

        go("script 1", SCRIPT)
        until(1, "waiting")
        self.assertEqual(self.pc("coder"), "image")
        self.pc(None)
        self.pc("image")
        until(1, "running")
        go("script 2", SCRIPT)
        until(1, "waiting")
        go("person", DEW)
        until(2, "waiting")
        self.assertEqual([w["client"] for w in self.status()["gateway"]["waiting"]], ["dewdrop", "pictures"])
        self.fake.answer = lambda n: {"status": "completed", "result": {"images": [{"index": 0, "b64_json": "UE5H"}]}}
        for _ in range(500):
            if len(got) == 3:
                break
            time.sleep(0.02)
        self.assertEqual(got, [("script 1", 200), ("person", 200), ("script 2", 200)])

    def test_a_pc_without_the_engine(self) -> None:
        self.pc("coder", models=["coder", "uncensored"])
        self.assertEqual(self.pick(), 409)
        self.assertEqual((self.model()["state"], self.model()["detail"]), ("unavailable", "The image model is not set up on the PC."))
        self.assertEqual(self.draw()[0], 503)
        self.assertEqual(self.model("uncensored")["state"], "ready")

    def test_from_uncensored_to_image_and_back(self) -> None:
        self.pc("coder")
        self.pick("uncensored")
        self.pc("coder")
        self.pc("uncensored")
        self.assertEqual(self.pick(), 202)
        self.assertEqual(self.pc("uncensored"), "uncensored")         # whoever waited for it gets a minute first
        self.assertEqual(self.model()["state"], "waiting")
        for _ in range(6):
            self.clock.t += 12
            want = self.pc("uncensored")
        self.assertEqual(want, "image")
        self.pc("image")
        self.assertEqual(self.model()["state"], "ready")
        self.assertEqual(self.model("uncensored")["model"], "image")

    def test_a_chat_never_reaches_the_engine_and_brings_coder_back(self) -> None:
        self.load()
        self.draw()
        got: list = []
        t = threading.Thread(target=lambda: got.append(self.req("POST", "/v1/chat/completions", {"model": "coder", "messages": []}, token=DEW)[0]))
        t.start()
        for _ in range(100):
            if self.status()["gateway"]["waiting"]:
                break
            time.sleep(0.02)
        self.assertEqual(self.pc("image"), "coder")
        self.assertEqual(got, [])
        self.pc("coder")
        t.join(5)
        self.assertEqual(got, [200])

    def test_refused_while_an_agent_works_and_the_other_way_round(self) -> None:
        self.pc("coder")
        lease = {"run_id": "r", "repo": "x"}
        self.req("POST", "/api/lease", {"action": "acquire", **lease}, token=TOKEN)
        self.assertEqual((self.pick(), self.model()["state"]), (409, "blocked"))
        self.req("POST", "/api/lease", {"action": "release", **lease}, token=TOKEN)
        self.load()
        claim = json.loads(self.req("POST", "/api/jobs/claim", {"worker": "w"}, token=TOKEN)[2])
        self.assertEqual(claim.get("hold"), "image model in use")

    def test_leaving_stops_the_engine(self) -> None:
        self.load()
        self.fake.answer = lambda n: {"status": "generating", "progress": {"stage": "sampling", "completed": 1, "total": 8}}
        req = urllib.request.Request(self.base + "/v1/images", json.dumps(JOB).encode(), {"Authorization": f"Bearer {DEW}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            r.readline()
        for _ in range(100):
            if self.fake.cancelled and not self.status()["gateway"]["running"]:
                break
            time.sleep(0.05)
        self.assertEqual(self.fake.cancelled, ["/sdcpp/v1/jobs/job_1/cancel"])
        self.assertEqual(self.status()["gateway"]["recent"][0]["status"], 499)

    def test_a_failure_tells_the_person_but_keeps_the_prompt_out_of_the_records(self) -> None:
        self.load()
        self.fake.answer = lambda n: {"status": "failed", "error": {"code": "x", "message": "SECRET-WORDS out of memory"}}
        seen = self.draw()[1]
        self.assertIn("could not make this", seen[-1]["error"])
        self.assertNotIn("SECRET", json.dumps(seen) + json.dumps(self.status()))

    def test_the_status_page_sees_the_engine_as_ready(self) -> None:
        self.load()
        self.clock.t += 5
        self.pc("image")
        app_ = self.servers[-1].app
        app_.probe["t"] = None
        self.assertEqual(app_.model()["state"], "ready")


class PhotoTest(unittest.TestCase):
    def test_only_a_picture_goes_in(self) -> None:
        for start in (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xe0"):
            photo = base64.b64encode(start + b"rest").decode()
            self.assertEqual(app.image_job({**JOB, "photo": photo})["ref_images"], [photo])
        self.assertNotIn("ref_images", app.image_job(JOB))
        for bad in ("/etc/passwd", "http://127.0.0.1/x.png", "", None, 5, ["iVBORw0KGgo="], base64.b64encode(b"GIF89a").decode(), "data:image/png;base64,iVBORw0KGgo="):
            with self.assertRaises(ValueError):
                app.image_job({**JOB, "photo": bad})
        with self.assertRaises(ValueError):
            app.image_job({**JOB, "ref_images": ["iVBORw0KGgo="]})


if __name__ == "__main__":
    unittest.main()
