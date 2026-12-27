"""The checker: every quote in an answer must really be in a source it cites (chat/SPEC.md §13.1).

Pure functions, no I/O. Tests: chat/tests/test_step_verify.py
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-", "−": "-", "­": None})
_ELLIPSIS = re.compile(r"\.\.\.|…|\[\s*(?:\.\.\.|…)\s*\]")
_CITE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
_INLINE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')
STRENGTH_WORDS = ("evidence", "bewijs", "bewijskracht", "studies", "onderzoek")


def normalize(text: str) -> str:
    r"""Lower case, straight quotes, plain dashes, no soft hyphens, single spaces, stripped (SPEC §13.1).
    Steps: t = (text or "").translate(_QUOTES).lower()   (_QUOTES maps '' ' '""„ to ' " and –—− to -, drops the soft hyphen)
           return re.sub(r"\s+", " ", t).strip()
    Tests: test_step_verify.py::test_normalize
    """
    t = (text or "").replace("\\n", " ").translate(_QUOTES).lower()
    return re.sub(r"\s+", " ", t).strip()


def find_quote(quote: str, text: str) -> bool:
    r"""True when the quote is in the text; an ellipsis splits it into parts that must appear in order (SPEC §13.1).
    Steps: hay = normalize(text)
           parts = [normalize(p).strip(" '\".,;:") for p in _ELLIPSIS.split(quote or "")]   (_ELLIPSIS: ... … [...])
           keep only parts of 3+ characters; none left -> False
           pos = 0; for each part: i = hay.find(part, pos); i < 0 -> False; pos = i + len(part)
            return True
    Tests: test_step_verify.py::test_find_quote_exact_and_tolerant and ::test_find_quote_catches_changes
    """
    hay = normalize(text)
    parts = [normalize(p).strip(" '\".,;:") for p in _ELLIPSIS.split(quote or "")]
    parts = [p for p in parts if len(p) >= 3]
    if not parts:
        return False
    pos = 0
    for part in parts:
        i = hay.find(part, pos)
        if i < 0:
            return False
        pos = i + len(part)
    return True


def _soft(text: str) -> str:
    """normalize() without the lower case: the same characters at the same places, so a span found in
    _soft(text).lower() can be cut out of _soft(text) with its capitals."""
    return re.sub(r"\s+", " ", (text or "").replace("\\n", " ").translate(_QUOTES)).strip()


def _line_starts(text: str) -> str:
    """As _soft, character for character, but a space where a new line, list item or paragraph starts is a "\n". A line that
    goes on in lower case is only wrapped (PDFs), so that stays a space."""
    t = (text or "").replace("\\n", " ").translate(_QUOTES)

    def gap(m: re.Match) -> str:
        after = t[m.end():m.end() + 1]
        return "\n" if m.group().count("\n") > 1 or ("\n" in m.group() and not after.islower()) else " "
    return re.sub(r"\s+", gap, t.strip())


REACH = 300               # how far a quote may grow on each side to become a whole sentence
_END = re.compile(r"""[.!?]["')\]]*(?=\s+[^a-z\s]|\s*$)|(?=\n)|$""")
_WHOLE = re.compile(r"""["')\]]*(?:[.!?;:]["')\]]*(?=\s|$)|\s*$|\n)""")


def whole_sentence(lines: str, start: int, end: int) -> tuple[int, int]:
    """The span grown to whole sentences: half a sentence can say something else ("antibiotics are not indicated", without
    its "If the risk is low"). A side whose sentence goes on for more than REACH characters stays as it is."""
    whole = _WHOLE.match(lines, end)
    if whole:
        end = len(lines[:whole.end()].rstrip())         # with its full stop
    else:
        m = _END.search(lines, end)
        if m and m.end() - end <= REACH:
            end = m.end()
    before = lines[:start]
    if before.strip() and before[-1:] != "\n" and not re.search(r"""[.!?]["')\]]*\s*$""", before):
        ends = [m.end() for m in re.finditer(r"""[.!?]["')\]]*\s+(?=[^a-z\s])|\n""", before)]
        at = ends[-1] if ends else 0
        if start - at <= REACH:
            start = at
    return start, end


ALIGN_MIN = 0.88          # how close a quote must be to a span of the source to be swapped for that span


def fix_quote(quote: str, text: str) -> tuple[str | None, str]:
    """A quote the model copied, made exactly true to the source (SPEC §15.4): (quote, how).
      "exact"    it is in the source as it is (find_quote), and is made of whole sentences;
      "extended" it is, but cut inside a word or a sentence ("antibiotics are not indi"): it grows to the whole sentence;
      "aligned"  it is not, but a span of the source is at least ALIGN_MIN alike (a changed space, quote mark, a lost
                 "²", a dropped bracket): that span, word for word, replaces it;
      (None, "") nothing in the source is close enough.
    The promise stays: whatever comes back is word for word in the source."""
    q = normalize(quote).strip(" '\".,;:")
    if len(q) < 3:
        return None, ""
    src = _soft(text)
    low = src.lower()
    if _ELLIPSIS.search(quote or ""):
        return (quote, "exact") if find_quote(quote, text) else (None, "")
    i = low.find(q)
    if i >= 0:
        start, end = i, i + len(q)
        while q[0].isalnum() and start > 0 and low[start - 1].isalnum():
            start -= 1
        while q[-1].isalnum() and end < len(low) and low[end].isalnum():
            end += 1
        start, end = whole_sentence(_line_starts(text), start, end)
        same = start == i and not re.search(r"\w", src[i + len(q):end])       # only a full stop more
        return (quote, "exact") if same else (src[start:end].strip(), "extended")
    if len(q.split()) < 4:
        return None, ""
    bounds = [0] + [m.end() for m in re.finditer(r"[.!?;:](?=\s)\s*", low)] + [len(low)]
    best, best_r = None, 0.0
    for a in range(len(bounds) - 1):
        for k in (1, 2, 3):
            if a + k >= len(bounds):
                break
            s0, s1 = bounds[a], bounds[a + k]
            win = low[s0:s1]
            if len(win) < len(q) * 0.6:
                continue
            sm = SequenceMatcher(None, q, win, autojunk=False)
            if sm.real_quick_ratio() < ALIGN_MIN * 0.5:
                continue
            blocks = [b for b in sm.get_matching_blocks() if b.size >= 3]
            if not blocks:
                continue
            b0, b1 = blocks[0].b, blocks[-1].b + blocks[-1].size
            while b0 > 0 and win[b0 - 1].isalnum():
                b0 -= 1
            while b1 < len(win) and win[b1].isalnum():
                b1 += 1
            r = SequenceMatcher(None, q, win[b0:b1], autojunk=False).ratio()
            if r > best_r:
                best, best_r = (s0 + b0, s0 + b1), r
    if best and best_r >= ALIGN_MIN:
        start, end = whole_sentence(_line_starts(text), *best)
        return src[start:end].strip(" ,;:"), "aligned"
    return None, ""


def is_title(quote: str, title: str) -> bool:
    """A "quote" that is really the source's title (with its journal and year): never a passage."""
    q, t = normalize(quote).strip(" '\".,;:"), normalize(title).strip(" .")
    if not t or len(t) < 12:
        return False
    if q.startswith(t) and re.fullmatch(r"[\s.:]*(\(.*\)|.*\b(19|20)\d\d\b.*)?[\s.)]*", q[len(t):]):
        return True                                      # the title, maybe with "(Meta-analysis · Journal · 2023)"
    return SequenceMatcher(None, q, t, autojunk=False).ratio() >= 0.85


def cites_in(text: str) -> list[int]:
    r"""Every [n] (also [1, 2] and [1; 2]) in the text, in order, without duplicates: for each _CITE match split group(1) on ","
    and append int(x) when it is not in the list yet.
    """
    result: list[int] = []
    for m in _CITE.finditer(text):
        for x in re.split(r"[,;]", m.group(1)):
            n = int(x)
            if n not in result:
                result.append(n)
    return result


def _strip_marks(t: str) -> str:
    r"""A quote's text without its [n] and its quote marks: _CITE.sub("", t).strip(), then .strip(' "“”\'‘’').strip().
    """
    return _CITE.sub("", t).strip().strip(' "“”\'‘’').strip()


def quotes(answer: str) -> list[dict]:
    r"""Blockquote groups and inline quotes of 4+ words, in order, as {"text", "cites"} (SPEC §13.1).
    Line by line over answer.split("\n"):
      - a line starting with ``` toggles "in code"; lines in code are skipped
      - a line whose lstrip() starts with ">": collect it and the following ">" lines (the text after ">", stripped);
        raw = " ".join(group); append {"text": _strip_marks(raw), "cites": cites_in(raw)}
      - otherwise each _INLINE match (group 1 or 2 is the quote) with 4+ words: cites = cites_in of a [..] right after the
        closing quote (re.match(r"\s*(\[(\d+(?:\s*[,;]\s*\d+)*)\])", rest of the line)), else []; append {"text": q.strip(), "cites"}
    """
    result: list[dict] = []
    in_code = False
    i = 0
    lines = answer.split("\n")
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if not in_code and line.lstrip().startswith(">"):
            group_lines: list[str] = []
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                group_lines.append(lines[i].lstrip()[1:].strip())
                i += 1
            # A quote ends at its [n]: what follows in the same blockquote is a new quote, or (when it does not start
            # with a quote mark) the model's own comment, which is no quote at all.
            parts: list[list[str]] = [[]]
            for gl in group_lines:
                parts[-1].append(gl)
                if re.search(r"\[\d+(?:\s*[,;]\s*\d+)*\]\s*\.?$", gl):
                    parts.append([])
            for k, part in enumerate(p for p in parts if p):
                if k > 0 and not part[0].startswith(('"', "“", "„", "'", "‘")):
                    continue
                raw = " ".join(part)
                result.append({"text": _strip_marks(raw), "cites": cites_in(raw)})
            continue
        if not in_code:
            for m in _INLINE.finditer(line):
                q = m.group(1) or m.group(2)
                if len(q.split()) >= 4:
                    rest = line[m.end():]
                    cite_m = re.match(r"\s*(\[(\d+(?:\s*[,;]\s*\d+)*)\])", rest)
                    cites = cites_in(cite_m.group(1)) if cite_m else []
                    result.append({"text": q.strip(), "cites": cites})
        i += 1
    return result


def sentences(answer: str) -> list[dict]:
    r"""Sentences outside quotes, headings and code, as {"text", "cites"} (SPEC §13.1).
    Line by line: skip code (``` toggles), empty lines and lines starting with ">" or "#"; drop a list marker
    (r"^([-*+]|\d+\.)\s+"); replace each inline quote (_INLINE) by '"q"'; split on r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[*])";
    each non-empty part -> {"text": part, "cites": cites_in(part)}
    """
    result: list[dict] = []
    in_code = False
    _SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[*])")
    for line in answer.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line.strip() or line.lstrip().startswith(">") or line.lstrip().startswith("#"):
            continue
        text = re.sub(r"^([-*+]|\d+\.)\s+", "", line.strip())
        text = _INLINE.sub('"q"', text)
        for part in _SENTENCE_SPLIT.split(text):
            part = part.strip()
            if part:
                result.append({"text": part, "cites": cites_in(part)})
    return result


# Sections that summarise the quotes below them (SPEC §15.5): their sentences need no [n].
SUMMARY_HEADINGS = re.compile(r"short answer|kort antwoord|summary|samenvatting|conclusi|strength|sterkte|bewijskracht", re.I)


# Sentences about the sources themselves ("the sources give no information on dosing") make no claim of their own.
_SRC = r"(bron|bronnen|richtlijn|richtlijnen|source|sources|guideline|guidelines)"
_NEG = r"(geen|niet|no|not|nothing|niets)"
_INFO = r"(informatie|gegevens|vermeld\w*|noem\w*|beschrij\w*|beschreven|over|information|data|details|mention\w*|describ\w*|say|cover\w*|address\w*)"
ABOUT_SOURCES = re.compile(rf"\b{_SRC}\b.{{0,80}}\b{_NEG}\b.{{0,80}}\b{_INFO}\b|\b{_NEG}\b.{{0,40}}\b{_INFO}\b.{{0,80}}\b{_SRC}\b", re.I)


def not_a_claim(sentence: str) -> bool:
    """A lead-in to a quote (ends with ":") or a sentence about what the sources do not say: never "uncited"."""
    t = sentence.strip()
    return t.endswith(":") or bool(ABOUT_SOURCES.search(t))


def summary_sentences(answer: str) -> list[str]:
    r"""The sentences that summarise the quotes and need no [n] (SPEC §15.5), in order.
      no line of the answer starts with "#" (re.search(r"^\s*#", answer, re.M) is None) -> []
      Split the answer into sections at heading lines (a line whose lstrip() starts with "#", outside ``` code blocks; a line
      starting with ``` toggles code). The text before the first heading is a section with the name "". A section's name is
      its heading line with the "#"s and spaces stripped from the left, then stripped.
      For each section whose name is "" or matches SUMMARY_HEADINGS: add [x["text"] for x in sentences(the section's lines joined by "\n")].
    Tests: test_step_flow.py::test_summary_sentences
    """
    if re.search(r"^\s*#", answer, re.M) is None:
        return []
    sections: list[tuple[str, list[str]]] = []
    current_name = ""
    current_lines: list[str] = []
    in_code = False
    for line in answer.split("\n"):
        if line.startswith("```"):
            in_code = not in_code
            current_lines.append(line)
            continue
        if in_code:
            current_lines.append(line)
            continue
        heading_m = re.match(r"^(#+)\s*(.*)", line)
        if heading_m:
            sections.append((current_name, current_lines))
            current_name = heading_m.group(1).rstrip() + " " + heading_m.group(2).strip()
            current_lines = []
        else:
            current_lines.append(line)
    sections.append((current_name, current_lines))
    result: list[str] = []
    for name, lines in sections:
        if name == "" or SUMMARY_HEADINGS.search(name):
            section_text = "\n".join(l for l in lines if not l.startswith("```"))
            for x in sentences(section_text):
                result.append(x["text"])
    return result


def check(answer: str, sources: list[dict]) -> dict:
    r"""The report for an answer and its sources ([{"n", "text"}]), SPEC §13.1.
      by_n = {int(s["n"]): s.get("text") or "" for s in sources}
      quotes: each q in quotes(answer): no cites -> {**q, "ok": False, "why": "no source"}; else ok = any(find_quote(q["text"],
        by_n[n]) for n in q["cites"] if n in by_n), why = "" if ok else "not in source " + ", ".join(the cites)
      uncited: over sents = sentences(answer): 8+ words (len(re.findall(r"\w+", text))) and no cites -> listed, EXCEPT the
        last sentence when it contains one of STRENGTH_WORDS (after normalize): the closing line on evidence strength
      bad_refs: every n cited in quotes or sentences that is not in by_n, sorted
      ok = all quotes ok and no bad_refs; return {"ok", "quotes", "uncited", "bad_refs"}
    Tests: test_step_verify.py::test_check_report, ::test_check_bad_refs_and_no_source, ::test_check_uncited_claims_are_strict
    """
    by_n = {int(s["n"]): s.get("text") or "" for s in sources}
    quoted: list[dict] = []
    cited_nums: set[int] = set()
    for q in quotes(answer):
        cited_nums.update(q["cites"])
        if not q["cites"]:
            quoted.append({**q, "ok": False, "why": "no source"})
        else:
            ok = any(find_quote(q["text"], by_n[n]) for n in q["cites"] if n in by_n)
            cited = [n for n in q["cites"] if n in by_n]
            why = "" if ok else "not in source " + ", ".join(str(c) for c in cited)
            quoted.append({**q, "ok": ok, "why": why})
    sents = sentences(answer)
    summary = set(summary_sentences(answer))
    uncited: list[str] = []
    for idx, s in enumerate(sents):
        cited_nums.update(s["cites"])
        if s["text"] in summary or not_a_claim(s["text"]):
            continue
        if not s["cites"] and len(re.findall(r"\w+", s["text"])) >= 8:
            if idx == len(sents) - 1 and any(w in normalize(s["text"]) for w in STRENGTH_WORDS):
                continue
            uncited.append(s["text"])
    bad_refs = sorted(n for n in cited_nums if n not in by_n)
    ok = all(q["ok"] for q in quoted) and not bad_refs
    return {"ok": ok, "quotes": quoted, "uncited": uncited, "bad_refs": bad_refs}
