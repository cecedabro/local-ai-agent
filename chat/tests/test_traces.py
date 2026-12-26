"""Nothing a person wrote may end up outside the encrypted database: not in a log, not in a crash dump. Made-up text only. Human-owned (security code)."""
from __future__ import annotations

import logging
import resource
import subprocess
import sys
from pathlib import Path

import pytest

from coder import answer
from test_accept_core import ADMIN, H, login, make_client
from test_accept_core import gw  # noqa: F401 - a fixture

SECRET = "kwartelflonk"


def test_an_answer_that_fails_logs_only_the_kind_of_error(tmp_path, gw, monkeypatch, caplog):  # noqa: F811
    async def breaks(*a, **kw):
        raise ValueError(f"can't read {SECRET}")
        yield  # pragma: no cover
    monkeypatch.setattr(answer, "run_answer", breaks)
    with make_client(tmp_path, gw) as c, caplog.at_level(logging.DEBUG):
        login(c, *ADMIN)
        chat = c.post("/api/chats", json={"title": SECRET}, headers=H).json()["id"]
        r = c.post(f"/api/chats/{chat}/messages", json={"content": f"about {SECRET}"}, headers=H)
        assert "Something went wrong" in r.text and SECRET not in r.text
    assert "answer failed: ValueError at test_traces.py:" in caplog.text and SECRET not in caplog.text


def test_no_crash_dumps(tmp_path, gw, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(resource, "setrlimit", lambda *a: seen.append(a))        # not for real: the tests' own process would keep it
    with make_client(tmp_path, gw):
        assert seen == [(resource.RLIMIT_CORE, (0, 0))]


@pytest.mark.parametrize("file", ["status/app.py", "pc/tls-front/front.py"])
def test_the_programs_a_chat_passes_through_make_no_crash_dumps(file):
    root = Path(__file__).parents[2]
    code = ("import runpy, resource, sys\n"
            "class Stop(Exception): pass\n"
            f"m = runpy.run_path({str(root / file)!r}, run_name='x')\n"
            "def stop(*a, **k): raise Stop\n"
            "m['main'].__globals__.update(make_server=stop, Front=stop)\n"
            "try: m['main']()\n"
            "except Stop: pass\n"
            "print(resource.getrlimit(resource.RLIMIT_CORE)[0])")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "0", r.stderr[-400:]
