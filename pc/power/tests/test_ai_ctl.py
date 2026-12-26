"""ai-ctl with stub systemctl/journalctl/docker/cv-gpu-swap and a fake gatekeeper: the off switch (hold), on, cv on/off.

Run: python3 -m unittest discover -s pc/power/tests (part of `make test`).
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CTL = Path(__file__).resolve().parent.parent / "ai-ctl"
STUB = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$LOG"
if [[ "$(basename "$0")" == systemctl && "$1" == is-active ]]; then [[ -e "$ACTIVE" ]]; exit; fi
exit 0
"""


class FakeGate(BaseHTTPRequestHandler):
    state: dict
    calls: list

    def log_message(self, *_: object) -> None:
        pass

    def _reply(self, code: int = 200) -> None:
        st = self.state
        data = json.dumps({"state": st["state"], "detail": st.get("detail", "stack not loaded"), "retry_after": None,
                           "since": None, "idle_timeout_s": 600, "active_until": None}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        self._reply()

    def do_POST(self) -> None:  # noqa: N802
        self.calls.append(self.path)
        if self.path.startswith("/v1/warmup"):
            self.state["state"] = "active"
        elif self.path == "/v1/cooldown":
            self.state["state"] = "idle"
        self._reply(202)


class AiCtlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.d = Path(tempfile.mkdtemp())
        (self.d / "bin").mkdir()
        for name in ("systemctl", "journalctl", "docker", "swap"):
            (self.d / "bin" / name).write_text(STUB)
            (self.d / "bin" / name).chmod(0o755)
        self.flags, self.hold, self.log = self.d / "run-ai", self.d / "lib-ai" / "hold", self.d / "log"
        self.gate_state: dict = {"state": "idle"}
        handler = type("G", (FakeGate,), {"state": self.gate_state, "calls": []})
        self.posts = handler.calls
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.env = dict(os.environ, PATH=f"{self.d / 'bin'}:{os.environ['PATH']}", LOG=str(self.log),
                        ACTIVE=str(self.d / "active"), AI_FLAGS=str(self.flags), AI_HOLD=str(self.hold),
                        AI_GATE_URL=f"http://127.0.0.1:{self.srv.server_port}", AI_SWAP=str(self.d / "bin" / "swap"),
                        AI_CODER_URL="http://127.0.0.1:9", AI_POLL_S="0.1", CV_DIR=str(self.d / "nope"), NO_COLOR="1")

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def ctl(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(CTL), *args], env=self.env, capture_output=True, text=True, timeout=30)

    def calls(self) -> str:
        return self.log.read_text() if self.log.exists() else ""

    def test_off_holds_and_stops_coder(self) -> None:
        res = self.ctl("off")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.hold.exists())
        self.assertTrue((self.flags / "paused").exists())
        self.assertIn("systemctl stop llama-server", self.calls())
        self.assertIn("systemctl stop image-server", self.calls())
        self.assertEqual(self.posts, [])                          # the gate was idle: nothing to stop
        self.assertIn("ai on", res.stdout)

    def test_pause_and_stop_are_off(self) -> None:
        for verb in ("pause", "stop"):
            self.assertEqual(self.ctl(verb).returncode, 0)
            self.assertTrue(self.hold.exists())
            self.hold.unlink()

    def test_off_also_stops_the_cv_stack(self) -> None:
        self.gate_state["state"] = "active"
        res = self.ctl("off")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.posts, ["/v1/cooldown"])
        self.assertTrue(self.hold.exists())

    def test_off_with_the_gatekeeper_down_runs_the_swap_back_itself(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.flags.mkdir()
        (self.flags / "gpu-gate").touch()
        res = self.ctl("off")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("swap out", self.calls())

    def test_on_lifts_the_hold_and_starts_coder(self) -> None:
        self.ctl("off")
        res = self.ctl("on")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(self.hold.exists())
        self.assertFalse((self.flags / "paused").exists())
        self.assertIn("systemctl start llama-server", self.calls())

    def test_on_while_the_cv_stack_runs_leaves_coder_to_the_swap_back(self) -> None:
        self.flags.mkdir()
        (self.flags / "gpu-gate").touch()
        (self.flags / "paused").touch()
        res = self.ctl("on")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.flags / "paused").exists())
        self.assertNotIn("systemctl start", self.calls())
        self.assertIn("ai cv off", res.stdout)

    def test_cv_on_is_refused_while_off(self) -> None:
        self.ctl("off")
        res = self.ctl("cv", "on")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ai on", res.stderr)
        self.assertEqual(self.posts, [])

    def test_cv_on_pins_and_cv_off_cools_down(self) -> None:
        res = self.ctl("cv", "on")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.posts, ["/v1/warmup?pin=1"])
        res = self.ctl("gpu", "off")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.posts[-1], "/v1/cooldown")

    def test_status(self) -> None:
        res = self.ctl("status")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("AI         ● on", res.stdout)
        self.assertIn("coder", res.stdout)
        self.ctl("off")
        res = self.ctl("status")
        self.assertIn("off since", res.stdout)
        self.assertIn("free (nothing on it)", res.stdout)

    def test_logs_and_help_and_unknown(self) -> None:
        self.assertEqual(self.ctl("logs", "gate", "20").returncode, 0)
        self.assertIn("journalctl -u cv-gpu-gate -n 20", self.calls())
        self.assertEqual(self.ctl("logs", "coder", "x;y").returncode, 1)
        res = self.ctl("help")
        for cmd in ("ai off", "ai on", "ai status", "ai cv on", "ai cv off", "ai cv matcher", "ai logs"):
            self.assertIn(cmd, res.stdout)
        self.assertEqual(self.ctl("reboot").returncode, 2)


if __name__ == "__main__":
    unittest.main()
