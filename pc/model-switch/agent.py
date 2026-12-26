#!/usr/bin/env python3
"""Model switch, PC side: asks the agent-status service which model should run, and reports which one does.

It only makes outgoing calls (POST <STATUS_URL>/api/model/agent every POLL_S), so the PC needs no extra open port.
The answer can only name one of MODELS; the switch itself is one root helper (`ai-model-swap`, via sudo -n).
Python 3.11+, standard library only. Contract: status/SPEC.md §17.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

MODELS = ("coder", "uncensored", "image")
ENGINE = "sd-cpp-local"          # what the image engine answers on /v1/models


def log(msg: str) -> None:
    print(msg, flush=True)


class Agent:
    def __init__(self, *, status_url: str, token: str, llama_url: str = "http://127.0.0.1:8080",
                 llama_key: str = "",
                 swap_cmd: list[str] | None = None, choice: Path = Path("/run/ai-model/override.env"),
                 image_choice: Path = Path("/run/ai-model/image"), conf: Path = Path("/etc/llama"),
                 off_files: tuple[Path, ...] = (Path("/var/lib/ai/hold"), Path("/run/ai/paused"), Path("/run/ai/gpu-gate")),
                 proc: Path = Path("/proc"), load_timeout: float = 300, smi: str = "", clock: Callable[[], float] = time.monotonic) -> None:
        self.status_url, self.token, self.llama_url = status_url.rstrip("/"), token, llama_url.rstrip("/")
        self.llama_key = llama_key
        self.swap_cmd = swap_cmd or ["sudo", "-n", "/usr/local/sbin/ai-model-swap"]
        self.choice, self.off_files, self.load_timeout, self.clock = choice, off_files, load_timeout, clock
        self.image_choice, self.conf = image_choice, conf
        self.proc = proc
        self.read_from = 0                     # the disks' read counter (MB) just before a load
        self.loading = False                   # a model is being loaded: poll faster, the loading bar follows it
        self.failed = ""                       # why the last switch failed; sent until the service says "coder"
        self.loading_since: float | None = None
        self.next_beat = 0.0
        self.watch_until = 0.0
        self.watched = False                   # somebody looks at a progress bar: tell twice a second, with the meters
        self.smi = smi or shutil.which("nvidia-smi", path="/usr/lib/wsl/lib:/usr/bin") or ""
        self.disk_was: tuple[float, int] | None = None

    def selected(self) -> str:
        return "image" if self.image_choice.exists() else "uncensored" if self.choice.exists() else "coder"

    def models(self) -> list[str]:
        """What this PC can run: a model without its settings file is not set up."""
        return ["coder", *(m for m in ("uncensored", "image") if (self.conf / f"{m}.env").exists())]

    def off(self) -> bool:
        return any(p.exists() for p in self.off_files)

    def loaded(self) -> str | None:
        """The alias llama-server (or the image engine) answers with, or None while it loads or is down."""
        try:
            if self.selected() != "image":                                   # the image engine has no /health
                with urllib.request.urlopen(self.llama_url + "/health", timeout=3) as r:
                    if r.status != 200:
                        return None
            req = urllib.request.Request(self.llama_url + "/v1/models",      # this one needs the key, /health doesn't
                                         headers={"Authorization": f"Bearer {self.llama_key}"})
            with urllib.request.urlopen(req, timeout=3) as r:
                name = json.loads(r.read())["data"][0]["id"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return None
        return "image" if name == ENGINE else name if name in MODELS else None

    def disk_mb(self) -> int:
        """MB read from all disks since boot. A load reads the whole model file, so this is its real progress."""
        total = 0
        try:
            for line in (self.proc / "diskstats").read_text().splitlines():
                f = line.split()
                if re.fullmatch(r"sd[a-z]+|vd[a-z]+|nvme\d+n\d+", f[2]):       # whole disks, not their partitions
                    total += int(f[5])                                       # sectors of 512 bytes
        except (OSError, ValueError, IndexError):
            return 0
        return total // 2048

    def memory_mb(self) -> int | None:
        """How much of the model file the server has in memory (RssFile, readable without root). It drops once the
        file has been read and the server starts up."""
        pids = []
        for comm in self.proc.glob("[0-9]*/comm"):
            try:
                if comm.read_text().strip() in ("llama-server", "sd-server"):
                    pids.append(int(comm.parent.name))
            except (OSError, ValueError):
                continue
        try:
            for line in (self.proc / str(max(pids)) / "status").read_text().splitlines() if pids else []:
                if line.startswith("RssFile:"):
                    return int(line.split()[1]) // 1024
        except (OSError, ValueError, IndexError):
            pass
        return None

    def meters(self) -> dict:
        """What the PC does right now, for the page: the GPU's load, memory, power and temperature, and MB/s read from disk. Only numbers."""
        out: dict = {}
        now, mb = self.clock(), self.disk_mb()
        if self.disk_was and now > self.disk_was[0]:
            out["read"] = max(0, round((mb - self.disk_was[1]) / (now - self.disk_was[0])))
        self.disk_was = (now, mb)
        if self.smi:
            try:
                res = subprocess.run([self.smi, "--query-gpu=utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2)
                got = [round(float(v)) for v in res.stdout.splitlines()[0].split(",")]
                out.update(zip(("gpu", "vram", "vram_total", "watt", "temp"), got, strict=True))
            except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                pass                                                         # a meter less is no reason to stop
        return out

    def swap(self, verb: str) -> str:
        """Run the helper; "" when it worked, else why not."""
        try:
            res = subprocess.run([*self.swap_cmd, verb], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return str(exc)[:200]
        if res.returncode == 0:
            return ""
        return ((res.stderr or res.stdout).strip().splitlines() or [f"exit {res.returncode}"])[-1][:200]

    def report(self, body: dict) -> dict | None:
        req = urllib.request.Request(self.status_url + "/api/model/agent", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                out = json.loads(r.read() or b"{}")
                return out if isinstance(out, dict) else None
        except (OSError, ValueError):
            return None

    def step(self) -> None:
        loaded, off, selected = self.loaded(), self.off(), self.selected()
        if loaded == selected or off:
            self.loading_since = None
        elif selected != "coder":
            if self.loading_since is None:
                self.loading_since = self.clock()
            if self.clock() - self.loading_since > self.load_timeout:
                self.fail(f"the model was not ready after {self.load_timeout:.0f} s")
                loaded = None
        body = {"loaded": None if off else loaded, "off": off, "failed": self.failed, "models": self.models()}
        self.loading = loaded is None and not off
        if self.loading:
            body["rss"] = self.memory_mb()
            if body["rss"] is not None:                # what is in memory counts too: a file still cached is not read again
                body["mb"] = max(body["rss"], self.disk_mb() - self.read_from)
        else:
            self.read_from = self.disk_mb()
        if self.loading or self.watched:
            body["pc"] = self.meters()
        else:
            self.disk_was = None
        out = self.report(body)
        if out and out.get("watch"):
            self.watch_until = self.clock() + 10             # between loading and drawing there is a moment without either
        self.watched = self.clock() < self.watch_until
        if out is None or out.get("want") not in MODELS:
            return                                   # service away: leave the PC as it is
        want = out["want"]
        if want == "coder":
            self.failed = ""
        if want != self.selected() and not (want != "coder" and self.failed):
            log(f"switching to {want}")
            self.read_from = self.disk_mb()
            err = self.swap(want)
            self.loading = True
            self.loading_since = None
            if err and want != "coder":
                self.fail(err)
            elif err:
                log(f"switch to {want} failed: {err}")
        elif want != "coder" and not self.failed and not off and self.clock() >= self.next_beat:
            self.next_beat = self.clock() + 60
            self.swap("beat")

    def fail(self, why: str) -> None:
        log(f"{self.selected()} failed: {why}")
        self.failed, self.loading_since = why, None
        if self.selected() != "coder":
            self.swap("coder")


def main() -> None:
    env = os.environ
    agent = Agent(status_url=env["STATUS_URL"], token=env["STATUS_TOKEN"],
                  llama_url=env.get("LLAMA_URL", "http://127.0.0.1:8080"),
                  llama_key=env.get("LLAMA_API_KEY", ""), swap_cmd=shlex.split(env["SWAP_CMD"]) if env.get("SWAP_CMD") else None)
    poll = float(env.get("POLL_S", "2"))
    log(f"model switch: asking {agent.status_url} every {poll:g} s")
    while True:
        agent.step()
        time.sleep(min(poll, 0.4) if agent.loading or agent.watched else poll)


if __name__ == "__main__":
    main()
