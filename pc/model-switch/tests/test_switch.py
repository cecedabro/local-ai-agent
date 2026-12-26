"""The PC side of the model switch: the root helper with a stub systemctl, and the agent's decisions."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("model_agent", HERE / "agent.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class HelperTest(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp())
        (self.d / "bin").mkdir()
        (self.d / "bin" / "systemctl").write_text('#!/usr/bin/env bash\necho "$*" >> "$LOG"\n')
        (self.d / "bin" / "systemctl").chmod(0o755)
        (self.d / "flags").mkdir()
        (self.d / "m.gguf").touch()
        (self.d / "i.env").write_text(f"MODELS={self.d}\n")
        self.image = self.d / "run" / "image"
        self.conf, self.choice, self.log = self.d / "u.env", self.d / "run" / "override.env", self.d / "log"
        self.conf.write_text(f"MODEL={self.d / 'm.gguf'}\nALIAS=uncensored\n")
        self.env = dict(os.environ, PATH=f"{self.d / 'bin'}:{os.environ['PATH']}", LOG=str(self.log),
                        AI_FLAGS=str(self.d / "flags"), AI_HOLD=str(self.d / "hold"),
                        AI_UNCENSORED_ENV=str(self.conf), AI_MODEL_CHOICE=str(self.choice),
                        AI_IMAGE_ENV=str(self.d / "i.env"), AI_IMAGE_CHOICE=str(self.image))

    def run_(self, verb: str) -> int:
        return subprocess.run(["bash", str(HERE / "ai-model-swap"), verb], env=self.env, capture_output=True).returncode

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_there_and_back(self) -> None:
        self.assertEqual(self.run_("uncensored"), 0)
        self.assertIn("ALIAS=uncensored", self.choice.read_text())
        self.assertEqual(self.run_("coder"), 0)
        self.assertFalse(self.choice.exists())
        self.assertEqual(self.calls(), ["restart llama-server"] * 2)

    def test_image_and_the_way_back(self) -> None:
        self.run_("uncensored")
        self.assertEqual(self.run_("image"), 0)
        self.assertEqual((self.choice.exists(), self.image.exists()), (False, True))
        self.assertEqual(self.run_("uncensored"), 0)
        self.assertEqual((self.choice.exists(), self.image.exists()), (True, False))
        self.run_("image")
        self.assertEqual(self.run_("coder"), 0)
        self.assertEqual((self.choice.exists(), self.image.exists()), (False, False))
        self.assertEqual(self.calls(), [f"restart {u}-server" for u in ("llama", "image", "llama", "image", "llama")])

    def test_image_is_refused_when_off_or_not_set_up(self) -> None:
        (self.d / "hold").touch()
        self.assertEqual(self.run_("image"), 4)
        (self.d / "hold").unlink()
        (self.d / "i.env").write_text("MODELS=/nope\n")
        self.assertEqual(self.run_("image"), 3)
        (self.d / "i.env").unlink()
        self.assertEqual(self.run_("image"), 3)
        self.assertEqual((self.calls(), self.image.exists()), ([], False))

    def test_refused_while_off(self) -> None:
        for flag in (self.d / "hold", self.d / "flags" / "paused", self.d / "flags" / "gpu-gate"):
            flag.touch()
            self.assertEqual(self.run_("uncensored"), 4)
            self.assertEqual(self.run_("coder"), 0)          # clears the choice, starts nothing
            flag.unlink()
        self.assertEqual(self.calls(), [])

    def test_missing_model_or_alias_leaves_coder_running(self) -> None:
        self.conf.write_text("MODEL=/nope.gguf\nALIAS=uncensored\n")
        self.assertEqual(self.run_("uncensored"), 3)
        self.conf.write_text(f"MODEL={self.d / 'm.gguf'}\nALIAS=coder\n")
        self.assertEqual(self.run_("uncensored"), 3)
        self.assertEqual(self.run_("rm -rf"), 2)
        self.assertEqual(self.calls(), [])


class FakeAgent(mod.Agent):
    def __init__(self, d: Path) -> None:
        self.t, self.want, self.alias, self.err = 0.0, "coder", "coder", ""
        self.swaps: list[str] = []
        self.sent: list[dict] = []
        super().__init__(status_url="http://x", token="t", choice=d / "choice", off_files=(d / "hold",), image_choice=d / "image", conf=d,
                         clock=lambda: self.t)

    def loaded(self):
        return self.alias

    def report(self, body):
        self.sent.append(body)
        return {"want": self.want} if self.want else None

    def swap(self, verb):
        self.swaps.append(verb)
        if self.err and verb != "coder":
            return self.err
        if verb != "beat":
            self.choice.unlink(missing_ok=True)
            self.image_choice.unlink(missing_ok=True)
        if verb == "uncensored":
            self.choice.touch()
        elif verb == "image":
            self.image_choice.touch()
        return ""


class AgentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp())
        self.a = FakeAgent(self.d)

    def test_switches_only_when_asked(self) -> None:
        self.a.step()
        self.assertEqual(self.a.swaps, [])
        self.a.want = "uncensored"
        self.a.step()
        self.assertEqual(self.a.swaps, ["uncensored"])
        self.a.alias = "uncensored"
        self.a.want = "coder"
        self.a.step()
        self.assertEqual(self.a.swaps[-1], "coder")

    def test_image_is_a_third_choice(self) -> None:
        self.a.step()
        self.assertEqual(self.a.sent[-1]["models"], ["coder"])          # nothing else is set up in this folder
        (self.d / "image.env").touch()
        self.a.want = "image"
        self.a.step()
        self.assertEqual((self.a.swaps, self.a.selected()), (["image"], "image"))
        self.assertEqual(self.a.sent[-1]["models"], ["coder", "image"])
        self.a.alias, self.a.want = "image", "uncensored"
        self.a.step()
        self.assertEqual((self.a.swaps[-1], self.a.selected()), ("uncensored", "uncensored"))

    def test_an_image_engine_that_never_starts_goes_back(self) -> None:
        self.a.want = "image"
        self.a.step()
        self.a.alias = None
        self.a.step()
        self.a.t = 301
        self.a.step()
        self.assertEqual(self.a.swaps[-1], "coder")

    def test_service_away_or_odd_answer_changes_nothing(self) -> None:
        for want in (None, "rm -rf /"):
            self.a.want = want
            self.a.step()
        self.assertEqual(self.a.swaps, [])

    def test_failure_is_reported_and_not_retried(self) -> None:
        self.a.want, self.a.err = "uncensored", "model file missing"
        self.a.step()
        self.a.step()
        self.assertEqual(self.a.swaps, ["uncensored"])
        self.assertEqual(self.a.sent[-1]["failed"], "model file missing")
        self.a.want = "coder"
        self.a.step()
        self.a.step()
        self.assertEqual(self.a.sent[-1]["failed"], "")

    def test_load_that_never_finishes_goes_back(self) -> None:
        self.a.want = "uncensored"
        self.a.step()
        self.a.alias = None
        self.a.step()
        self.a.t = 301
        self.a.step()
        self.assertEqual(self.a.swaps[-1], "coder")
        self.assertIn("not ready", self.a.sent[-1]["failed"])

    def test_off_is_reported(self) -> None:
        (self.d / "hold").touch()
        self.a.step()
        self.assertEqual(self.a.sent[-1], {"loaded": None, "off": True, "failed": "", "models": ["coder"]})


class ProgressTest(unittest.TestCase):
    def test_reads_the_newest_llama_server(self) -> None:
        d = Path(tempfile.mkdtemp())
        for pid, name, kb in ((7, "llama-server", 9000 * 1024), (12, "llama-server", 5 * 1024), (30, "bash", 1)):
            (d / str(pid)).mkdir()
            (d / str(pid) / "comm").write_text(name + "\n")
            (d / str(pid) / "status").write_text(f"Name:\t{name}\nRssAnon:\t 1 kB\nRssFile:\t {kb} kB\n")
        (d / "diskstats").write_text("8 32 sdc 10 0 4096000 5 0 0 0\n8 33 sdc1 10 0 4096000 5 0 0 0\n7 0 loop0 1 0 999999 0\n")
        a = mod.Agent(status_url="http://x", token="t", proc=d)
        self.assertEqual((a.memory_mb(), a.disk_mb()), (5, 2000))
        a = mod.Agent(status_url="http://x", token="t", proc=d / "none")
        self.assertEqual((a.memory_mb(), a.disk_mb()), (None, 0))

    def test_the_meters(self) -> None:
        d = Path(tempfile.mkdtemp())
        smi = d / "nvidia-smi"
        smi.write_text("#!/bin/sh\necho '98, 11366, 12288, 325.40, 65'\n")
        smi.chmod(0o755)
        t, disk = [0.0], [1000]
        a = mod.Agent(status_url="http://x", token="t", smi=str(smi), clock=lambda: t[0])
        a.disk_mb = lambda: disk[0]
        gpu = {"gpu": 98, "vram": 11366, "vram_total": 12288, "watt": 325, "temp": 65}
        self.assertEqual(a.meters(), gpu)                    # no speed yet: that takes two looks
        t[0], disk[0] = 0.5, 2200
        self.assertEqual(a.meters(), {**gpu, "read": 2400})
        for odd in ("#!/bin/sh\nexit 9\n", "#!/bin/sh\necho 'No devices were found'\n", "#!/bin/sh\necho '98, 11366, [N/A], 3, 4'\n"):
            smi.write_text(odd)
            t[0] += 1
            self.assertEqual(a.meters(), {"read": 0})

    def test_the_meters_are_only_told_while_somebody_looks(self) -> None:
        a = FakeAgent(Path(tempfile.mkdtemp()))
        told, watch = [], [False]
        a.meters = lambda: {"gpu": 5}
        a.report = lambda body: told.append("pc" in body) or {"want": "coder", "watch": watch[0]}
        a.step()
        watch[0] = True
        a.step()
        a.step()
        watch[0] = False
        a.step()
        a.step()                                             # a moment longer: drawing begins right after loading
        a.t += 11
        a.step()
        a.step()
        self.assertEqual(told, [False, False, True, True, True, True, False])

    def test_only_sent_while_loading(self) -> None:
        a = FakeAgent(Path(tempfile.mkdtemp()))
        disk = [50_000]
        a.memory_mb, a.disk_mb = lambda: 1234, lambda: disk[0]
        a.step()
        self.assertNotIn("mb", a.sent[-1])
        a.want, a.alias = "uncensored", None
        a.step()
        self.assertEqual((a.sent[-1]["mb"], a.sent[-1]["rss"], a.loading), (1234, 1234, True))
        disk[0] = 57_000
        a.step()
        self.assertEqual(a.sent[-1]["mb"], 7000)
        a.alias = "uncensored"
        a.step()
        self.assertFalse(a.loading)


class LoadedTest(unittest.TestCase):
    def test_asks_llama_server_with_its_key(self) -> None:
        class Llama(BaseHTTPRequestHandler):                 # like the real one: /health is open, /v1/models is not
            def do_GET(self) -> None:  # noqa: N802
                ok = self.path == "/health" or self.headers.get("Authorization") == "Bearer k"
                body = json.dumps({"data": [{"id": "uncensored"}]}).encode()
                self.send_response(200 if ok else 401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_: object) -> None:
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Llama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_port}"
        self.assertEqual(mod.Agent(status_url="http://x", token="t", llama_url=url, llama_key="k").loaded(), "uncensored")
        self.assertIsNone(mod.Agent(status_url="http://x", token="t", llama_url=url).loaded())

    def test_knows_the_image_engine(self) -> None:
        class Engine(BaseHTTPRequestHandler):                # like the real one: every route needs the key, no /health
            def do_GET(self) -> None:  # noqa: N802
                ok = self.path == "/v1/models" and self.headers.get("Authorization") == "Bearer k"
                body = b'{"data": [{"id": "sd-cpp-local"}]}'
                self.send_response(200 if ok else 401)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_: object) -> None:
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Engine)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        d = Path(tempfile.mkdtemp())
        a = mod.Agent(status_url="http://x", token="t", llama_url=f"http://127.0.0.1:{srv.server_port}", llama_key="k", image_choice=d / "image")
        self.assertIsNone(a.loaded())                        # it still answers while llama-server should come back
        (d / "image").touch()
        self.assertEqual(a.loaded(), "image")


if __name__ == "__main__":
    unittest.main()
