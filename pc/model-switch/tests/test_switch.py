"""The PC side of the model switch: the root helper with a stub systemctl, and the agent's decisions."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import unittest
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
        self.conf, self.choice, self.log = self.d / "u.env", self.d / "run" / "override.env", self.d / "log"
        self.conf.write_text(f"MODEL={self.d / 'm.gguf'}\nALIAS=uncensored\n")
        self.env = dict(os.environ, PATH=f"{self.d / 'bin'}:{os.environ['PATH']}", LOG=str(self.log),
                        AI_FLAGS=str(self.d / "flags"), AI_HOLD=str(self.d / "hold"),
                        AI_UNCENSORED_ENV=str(self.conf), AI_MODEL_CHOICE=str(self.choice))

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
        super().__init__(status_url="http://x", token="t", choice=d / "choice", off_files=(d / "hold",),
                         clock=lambda: self.t)

    def loaded(self):
        return self.alias

    def report(self, body):
        self.sent.append(body)
        return {"want": self.want} if self.want else None

    def swap(self, verb):
        self.swaps.append(verb)
        if self.err and verb == "uncensored":
            return self.err
        if verb == "uncensored":
            self.choice.touch()
        elif verb == "coder":
            self.choice.unlink(missing_ok=True)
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
        self.assertEqual(self.a.sent[-1], {"loaded": None, "off": True, "failed": ""})


if __name__ == "__main__":
    unittest.main()
