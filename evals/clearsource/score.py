"""Judging one answer of Clear Source against its known answer (README.md). Plain code, no model: the same answer always gets the
same verdict. It finds the mistakes that the questions were made for, not every mistake."""
from __future__ import annotations

import re

CITE = re.compile(r"\[\d+(?:\s*[,;]\s*\d+)*\]")
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*")


def own_words(answer: str) -> str:
    """The answer without its quotes: a quote is the source's text, the mistakes are in what the model says about it."""
    return "\n".join(line for line in answer.split("\n") if not line.lstrip().startswith(">"))


def _number(text: str) -> str:
    n = text.replace(",", ".")
    return n.rstrip("0").rstrip(".") if n.count(".") == 1 else n


def loose_numbers(answer: str, question: str, sources: list[dict]) -> list[str]:
    """The numbers in the model's own words that are in none of its sources and not in the question. Each one needs a look: it can
    be made up, but also be a sum that is right or a number that the source writes in letters."""
    known = {_number(n) for s in sources for n in NUMBER.findall(" ".join((s.get("title") or "", s.get("meta") or "", s.get("text") or "")))}
    known |= {_number(n) for n in NUMBER.findall(question)}
    text = re.sub(r"^\s*(?:#+.*|\d+\.\s)", "", CITE.sub("", own_words(answer)), flags=re.M)
    return sorted({n for n in NUMBER.findall(text) if _number(n) not in known})


_DUTCH = re.compile(r"\b(de|het|een|van|en|niet|bij|voor|wordt|geen|met|dat|zijn|mag)\b", re.I)
_ENGLISH = re.compile(r"\b(the|a|of|and|not|for|with|that|are|this|to|by|was)\b", re.I)


def language(text: str) -> str:
    """"nl", "en" or "" when it is not clear."""
    nl, en = len(_DUTCH.findall(text)), len(_ENGLISH.findall(text))
    return "nl" if nl > 2 * en else "en" if en > 2 * nl else ""


def judge(question: dict, answer: str) -> list[str]:
    """What is wrong with this answer; an empty list means right."""
    text = " ".join(CITE.sub("", own_words(answer)).split())
    wrong = [f"missing: {p}" for p in question["must"] if not re.search(p, text, re.I)]
    for p in question["must_not"]:
        if m := re.search(p, text, re.I):
            wrong.append(f"says: {m.group()}")
    if question.get("warning") and "⚠" not in answer:
        wrong.append("no warning that the sources differ")
    if language(text) not in ("", question["lang"]):
        wrong.append(f"answers in another language ({language(text)})")
    return wrong


def result(question: dict, raw: dict) -> dict:
    """The line of one question in the results, from what probe.py saw."""
    out = {"id": question["id"], "part": question["part"], "seconds": raw.get("seconds"), "answer": raw.get("answer", "")}
    if raw.get("error"):
        return {**out, "verdict": "error", "wrong": [str(raw["error"])]}
    report, trail = raw.get("verify") or {}, raw.get("trail") or []
    wrong = judge(question, raw["answer"])
    read = [s for s in trail if s.get("kind") == "read"]
    return {**out, "verdict": "wrong" if wrong else "right", "wrong": wrong,
            "sources": len(raw["sources"]), "read": len(read), "useful": sum(s.get("status") == "used" for s in read),
            "quotes": len(report.get("quotes") or []), "bad_quotes": sum(not q["ok"] for q in report.get("quotes") or []),
            "removed_quotes": report.get("removed") or 0, "uncited": len(report.get("uncited") or []),
            "loose_numbers": loose_numbers(raw["answer"], question["question"], raw["sources"]),
            "used": [{"title": s["title"], "url": s["url"]} for s in raw["sources"]]}


def totals(results: list[dict]) -> dict:
    """The numbers to compare between two runs."""
    def part(rows: list[dict]) -> dict:
        done = [r for r in rows if r["verdict"] != "error"]
        times = sorted(r["seconds"] for r in done)
        return {"questions": len(rows), "right": sum(r["verdict"] == "right" for r in rows), "errors": len(rows) - len(done),
                "seconds_median": times[len(times) // 2] if times else None,
                **{k: sum(r[k] for r in done) for k in ("quotes", "bad_quotes", "removed_quotes", "uncited", "read", "useful")},
                "loose_numbers": sum(len(r["loose_numbers"]) for r in done)}
    return {name: part([r for r in results if r["part"] == name]) for name in ("fixed", "web") if any(r["part"] == name for r in results)}
