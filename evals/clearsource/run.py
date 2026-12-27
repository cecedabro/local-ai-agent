"""Asks Clear Source the test questions on the real model and prints a score (README.md).

  python3 evals/clearsource/run.py                  all 30, with the code that is live (about 1.5 hours)
  python3 evals/clearsource/run.py --part fixed     the 20 with fixed documents
  python3 evals/clearsource/run.py --only unit,table
  python3 evals/clearsource/run.py --here           with the code of this checkout instead of the live code; nothing is deployed
  python3 evals/clearsource/run.py --against evals/clearsource/baseline.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import score  # noqa: E402

POD = ["kubectl", "--context", "homelab", "-n", "dewdrop", "exec", "-i", "deploy/dewdrop", "-c", "dewdrop", "--", "python3", "-"]
LIVE = 'import sys\nsys.path.insert(0, "/app")\n'
OVERLAY = '''import atexit, os, shutil, sys, tempfile
_new = tempfile.mkdtemp()
atexit.register(shutil.rmtree, _new, True)
for _name in ("coder", "webtools"):
    shutil.copytree("/app/" + _name, _new + "/" + _name)
for _path, _text in FILES.items():
    os.makedirs(os.path.dirname(_new + "/" + _path), exist_ok=True)
    with open(_new + "/" + _path, "w", encoding="utf-8") as _f:
        _f.write(_text)
sys.path[:0] = [_new, "/app"]
'''


def questions() -> list[dict]:
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))


def script(case: dict, here: bool) -> str:
    """The program for the pod: the code to test, the question without its answer, and probe.py."""
    case = {k: case[k] for k in ("part", "question", "docs", "pad_before") if k in case}
    start = LIVE
    if here:
        files = {str(p.relative_to(base)): p.read_text(encoding="utf-8")
                 for base, name in ((ROOT / "chat", "coder"), (ROOT / "tools", "webtools")) for p in sorted((base / name).rglob("*.py"))}
        start = f"FILES = {files!r}\n" + OVERLAY
    return f"{start}CASE = {case!r}\n" + (HERE / "probe.py").read_text(encoding="utf-8")


def ask(case: dict, here: bool) -> dict:
    """One question, tried twice: a busy or switching model is not a wrong answer."""
    raw = {}
    for _ in range(2):
        try:
            p = subprocess.run(POD, input=script(case, here), capture_output=True, text=True, timeout=1500)
        except subprocess.TimeoutExpired:
            raw = {"error": "took longer than 25 minutes"}
            continue
        line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), None)
        raw = json.loads(line[7:]) if line else {"error": (p.stderr.strip().splitlines() or ["no output"])[-1][:300]}
        if not raw.get("error"):
            break
    return raw


def small(results: list[dict]) -> dict:
    """What may be kept in git: the verdicts and numbers, without answers and texts of websites."""
    return {"totals": score.totals(results),
            "verdicts": {r["id"]: {"verdict": r["verdict"], "wrong": r["wrong"], "seconds": r["seconds"]} for r in results}}


def show(now: dict, before: dict | None) -> None:
    print()
    for part, t in now["totals"].items():
        old = ((before or {}).get("totals") or {}).get(part)
        print(f"{part}: {t['right']} of {t['questions']} right" + (f" (was {old['right']} of {old['questions']})" if old else ""))
        for k, v in t.items():
            if k not in ("right", "questions"):
                print(f"   {k.replace('_', ' ')}: {v}" + (f" (was {old.get(k)})" if old else ""))
    if before:
        for ident, v in now["verdicts"].items():
            was = before["verdicts"].get(ident, {}).get("verdict")
            if was and was != v["verdict"]:
                print(f"changed: {ident}: {was} -> {v['verdict']}")


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--part", choices=("fixed", "web"))
    a.add_argument("--only", default="", help="ids, with commas")
    a.add_argument("--here", action="store_true", help="test the code of this checkout")
    a.add_argument("--against", type=Path, help="an earlier result to compare with")
    a.add_argument("--out", type=Path, default=HERE / "results" / time.strftime("%Y-%m-%d-%H%M.json"))
    args = a.parse_args()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    todo = [q for q in questions() if (not args.part or q["part"] == args.part) and (not only or q["id"] in only)]
    if unknown := only - {q["id"] for q in todo}:
        a.error(f"no such question: {', '.join(sorted(unknown))}")
    before = json.loads(args.against.read_text(encoding="utf-8")) if args.against else None
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    for i, q in enumerate(todo, 1):
        r = score.result(q, ask(q, args.here))
        results.append(r)
        note = "; ".join(r["wrong"]) + (f"  (known limit: {q['known_limit']})" if q.get("known_limit") and r["wrong"] else "")
        print(f"{i:2}/{len(todo)} {r['verdict']:5} {r['seconds'] or 0:4}s {q['id']}  {note}", flush=True)
        args.out.write_text(json.dumps({**small(results), "results": results}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    show(small(results), before)
    print(f"\nAnswers: {args.out}")
    return 1 if any(r["verdict"] == "error" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
