"""Runs inside Dewdrop's pod, sent there by run.py: asks Clear Source one question and prints everything about the answer as one line
of JSON. It uses a database of its own in a temporary folder; the real one, with the chats, is never opened."""
import asyncio
import json
import os
import sys
import tempfile
import time
from types import SimpleNamespace

CASE = globals()["CASE"]                          # put in front of this file by run.py

from coder import inside, profiles, research, verify  # noqa: E402
from coder.db import DB                           # noqa: E402

SETTINGS = SimpleNamespace(**{"CTX_DEFAULT": 32768, "WAIT_LIMIT": 120, "GATEWAY_KEY": "", "HOME_CA": "",
                              **{a: "" for a in inside.ADDRESSES}, **{k: v for k, v in os.environ.items() if k in (*inside.ADDRESSES, "GATEWAY_KEY", "HOME_CA")}})
FILLER = "Paragraaf {}. Deze afdeling werkt volgens vaste afspraken, die elk jaar worden besproken met het hele team.\n\n"


async def ask() -> dict:
    seen: list[dict] = []
    check = verify.check

    def spy(answer: str, sources: list[dict]) -> dict:
        seen[:] = [{k: s.get(k) for k in ("n", "title", "url", "meta", "text")} for s in sources]
        return check(answer, sources)
    verify.check = spy
    with tempfile.TemporaryDirectory() as folder:
        db = DB(folder)
        db.init_schema()
        db.create_user("test", "x", ["chat", "evidence"])
        chat = db.create_chat("test", "evidence")
        if CASE["part"] == "fixed":                # only these documents: no websites, no PubMed
            db.set_profile_settings("test", "evidence", seeded=profiles.SEED_VERSION.get("evidence", 1), web=False)
            pad = "".join(FILLER.format(i) for i in range(CASE.get("pad_before", 0) // len(FILLER)))
            for doc in CASE["docs"]:
                db.add_source("test", "evidence", "file", doc["title"], content=pad + doc["text"])
        db.add_message(chat["id"], "user", CASE["question"])
        started, out = time.time(), {}
        async for event in research.run_evidence(db, SETTINGS, db.get_chat(chat["id"], "test"), True):
            name, _, data = event.partition("\ndata: ")
            if name == "event: done":
                out.update({k: json.loads(data)[k] for k in ("trail", "verify")})
            elif name == "event: error":
                out["error"] = json.loads(data).get("error") or "error"
        out["seconds"] = round(time.time() - started)
        if "trail" not in out:
            out.setdefault("error", "no answer")
        elif CASE["part"] == "fixed" and any(s.get("kind") == "search" for s in out["trail"]):
            out["error"] = "searched the web, but this question has fixed documents"
        elif any(s.get("status") == "error" for s in out["trail"]):
            out["error"] = "the model did not answer while a source was read"
        else:
            out["answer"], out["sources"] = db.get_messages(chat["id"], "test")[-1]["content"], seen
        return out


sys.stdout.write("RESULT " + json.dumps(asyncio.run(ask())) + "\n")
