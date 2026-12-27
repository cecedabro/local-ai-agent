"""Clear Source v2: the app does the research, the model only plans the searches and writes from the excerpts,
and the checker reads every answer (chat/SPEC.md §13.2). Tests: chat/tests/test_step_research.py
"""
from __future__ import annotations

import asyncio
import inspect
import json
import math
import re
import time
from typing import Any, AsyncIterator, Callable
from urllib.parse import quote_plus, urlsplit

import httpx

from . import answer, context, gateway, inside, pdfread, profiles, tools, verify

MAX_SEARCHES = 7
MAX_SOURCES = 20          # candidates gathered over all rounds
MAX_USED = 10             # sources the answer is written from
SOURCE_CHARS = 8000
PAGES_PER_SEARCH = 2
PUBMED_N = 8              # articles per PubMed search
MIN_FOUND = 3             # a PubMed search with fewer hits is tried again without filters and MeSH
MIN_USED = 3              # fewer useful sources than this after a round: one more round with new searches
MAX_ROUNDS = 2
MAX_PASSAGES = 4
PDF_PAGES, PDF_CHARS = 200, 400_000      # of a PDF; focus() then picks the part that fits the search
PUBMED_WEB = "https://pubmed.ncbi.nlm.nih.gov/?term="
PLAN_PROMPT = (
    "You plan literature searches for a medical question. Answer with JSON only: an object "
    '{"about": "<the question in one plain sentence, in the language of the question: who, what, which outcome>", "searches": [<at most 7 objects '
    '{"source": "pubmed" | "site:<domain>" | "web", "query": "<search terms>", "mesh": ["<MeSH heading>", ...]}>]}. '
    "PubMed: 2 to 4 searches, from specific to broad, with English search terms and synonyms, and in \"mesh\" up to "
    '4 official MeSH headings for the main concepts (for example "Renal Insufficiency, Chronic" or "Pregnancy"); leave '
    "out drugs too new for MeSH. Websites: choose the 1 to 3 sites that fit the question best (any question about a "
    "medicine, its dose, combining it or using it while pregnant: always farmacotherapeutischkompas.nl; "
    "drugs: "
    "farmacotherapeutischkompas.nl; general practice, primary care and common complaints: richtlijnen.nhg.org; children's doses: kinderformularium.nl; infections and vaccination: rivm.nl; "
    "specialist care: richtlijnendatabase.nl; side effects: lareb.nl; children's growth, feeding and development (youth health care): jgzrichtlijnen.nl; palliative and end-of-life care: palliaweb.nl; pregnancy, birth and gynaecology: nvog.nl; "
    "what a medicine is for and its side effects in plain words: apotheek.nl; EU approval and safety warnings: ema.europa.eu; "
    "when the Dutch sites may be silent: nice.org.uk (UK guidelines), who.int (international), cdc.gov (infections); "
    "patient advice: thuisarts.nl) and search them with 2 to 4 key words, no mesh: Dutch sites in Dutch, nice.org.uk, "
    "who.int, cdc.gov and ema.europa.eu in English. Use only these sources: {sources}. "
    "The user's notes on their sources are below; a source whose note fits the question must be searched (for "
    "example a site the user added for primary care, when the question is about primary care).{notes}")
FOLLOWUP_PROMPT = (
    "The searches below found too little for this medical question. Plan new searches with other words: synonyms, "
    "broader or related terms, the Dutch and the English word, fewer words per search, other sites. Do not repeat a "
    "search. Answer with JSON only, the same format as before, every search an object:\n"
    '{"about": "<the question in one sentence>", "searches": [{"source": "pubmed", "query": "erythromelalgia therapy", '
    '"mesh": ["Erythromelalgia"]}, {"source": "site:thuisarts.nl", "query": "branderige rode voeten"}]}\n'
    "Use only these sources: {sources}.")
EXTRACT_PROMPT = (
    "You read one source for a medical question. Copy, word for word, up to 4 passages of the source that help "
    "answer the question: whole sentences, exactly as written, in the source's own language; change nothing, not even "
    "a space, a bracket or a symbol, and never copy the title, the journal or the year. A passage "
    "must be about the subject of the question itself: a sentence about another medicine, group or condition does not help, however alike it is. Choose sentences that name "
    "what they are about; when one does not, copy the sentence before it with it. Answer "
    'with JSON only: {"quotes": ["...", "..."]}, or {"quotes": []} when nothing in the source helps.')
NO_EVIDENCE = {
    "nl": "Ik heb in de bronnen die ik doorzocht geen betrouwbaar bewijs gevonden voor deze vraag. Ik geef daarom "
          "geen antwoord uit eigen kennis. Probeer de vraag specifieker te stellen of voeg een bron toe.",
    "en": "I found no reliable evidence for this question in the sources I searched, so I won't answer from my own "
          "knowledge. Try asking more specifically, or add a source.",
}
UNREACHABLE = {
    "nl": "\n\nLet op: {} gaf geen antwoord (te druk of onbereikbaar). Probeer het over een minuut opnieuw.",
    "en": "\n\nNote: {} did not answer (too busy or unreachable). Try again in a minute.",
}
_DUTCH = {"de", "het", "een", "is", "bij", "van", "en", "niet", "wat", "hoe", "welke", "voor", "met", "zijn",
          "wordt", "mag", "kan", "helpt", "tegen", "tijdens", "patiënten", "dosis"}
_DUTCH_MORE = {"werkt", "wanneer", "waarom", "welk", "mijn", "ik", "kind", "kinderen", "zwanger", "zwangerschap",
               "eerste", "keus", "behandeling", "ouderen", "bijwerkingen", "veilig", "gebruiken", "nemen", "moet",
               "ook", "dat", "dit", "deze", "geen", "op", "aan", "bij", "naar", "uit", "als", "er", "heeft", "hebben"}


def answer_language(question: str) -> str:
    """The language to write the answer in: Dutch when the question looks Dutch (a short question needs one Dutch
    word, a longer one two), else English."""
    words = re.findall(r"[a-zà-ÿ]+", question.lower())
    hits = sum(1 for w in words if (w in _DUTCH or w in _DUTCH_MORE) and w != "is")   # "is" is English too
    return "Dutch (Nederlands)" if hits >= 2 or (hits and len(words) <= 4) else "English"
RULES = (
    "You are Clear Source. Answer ONLY from the passages of the numbered sources below; never use your own knowledge. "
    "Answer in Markdown: clear and complete, but no filler. Use these sections, each as a ## heading that is ONLY the "
    "section's name (no colon, no description after it), in this order, and leave a section out when no passage fits "
    "it; never fill a section with general statements or with passages about something else:\n"
    "- Short answer (in Dutch: Kort antwoord): two or three sentences with the practical answer, no blockquotes. Base "
    "it on the strongest sources: guidelines and medicine information (such as the Farmacotherapeutisch Kompas) "
    "before studies, studies before patient information.\n"
    "- Dutch guidelines (Nederlandse richtlijnen): what the guideline and medicine sources say.\n"
    "- Studies (Onderzoek): what the studies show, with their numbers (effects, doses, groups, follow-up).\n"
    "- Dosing and special groups (Dosering en bijzondere groepen): children, pregnancy, kidney or liver function, the "
    "elderly, interactions.\n"
    "- Strength of the evidence (Sterkte van het bewijs): the study types, their size and limitations.\n"
    "When sources disagree (another dose, week, threshold or advice), do not pick one silently: say so in the short "
    "answer and add a line starting with \"⚠ Sources differ:\" (in Dutch \"⚠ Bronnen verschillen:\") that names both "
    "sources and what each says; follow the guideline or medicine source.\n"
    "Build the sections after the short answer from verbatim quotes as Markdown blockquotes followed by their number, "
    'like > "exact words from the source" [2] (one quote per blockquote, a whole sentence, in the source\'s own '
    "language, never translated), and explain each quote in your own words in a normal paragraph below it, not inside "
    "the blockquote; every claim ends with its [n]. Quote only the passages listed under a source, exactly: never "
    "change or shorten numbers, units, names or words, never quote a title. In your own words, keep every number, unit, "
    "week and name exactly as the quote says it, and never add facts that are not in the sources. Use every quote only "
    "once. Call each source by the name it has in the list (for example Farmacotherapeutisch Kompas, "
    "Richtlijnendatabase, NHG-Standaarden, Thuisarts); never mix two names. In Dutch, write correct Dutch spelling. If "
    "the sources do not answer the question, say so plainly instead of answering.")


def looks_dutch(text: str) -> bool:
    r"""True when at least two of the question's words (re.findall(r"[a-zà-ÿ]+", lower case)) are in _DUTCH.
    """
    words = re.findall(r"[a-zà-ÿ]+", text.lower())
    return sum(1 for w in words if w in _DUTCH) >= 2


def enabled_sources(cfg: dict) -> list[str]:
    r"""The plan sources this profile allows, in this order: "pubmed" (once, when an enabled pubmed card exists), then
    "site:<domain>" for each enabled website card, then "web" when cfg["web"].
    """
    result = []
    for s in cfg.get("sources", []):
        if not s.get("enabled", True):
            continue
        if s["kind"] == "pubmed":
            result.append("pubmed")
        elif s["kind"] == "website":
            result.append(f"site:{s['domain']}")
    if cfg.get("web"):
        result.append("web")
    return result


def source_notes(cfg: dict) -> str:
    """One line per enabled website or PubMed card with a note: "- site:<domain> (<title>): <note>"."""
    lines = []
    for s in cfg.get("sources", []):
        if not s.get("enabled", True) or not (s.get("note") or "").strip():
            continue
        if s["kind"] == "website":
            lines.append(f"- site:{s['domain']} ({s.get('title') or s['domain']}): {s['note'].strip()}")
        elif s["kind"] == "pubmed":
            lines.append(f"- pubmed: {s['note'].strip()}")
    return ("\n" + "\n".join(lines)) if lines else ""


def plan_messages(question: str, cfg: dict) -> list[dict]:
    r"""The planning call's messages: [{"role": "system", "content": PLAN_PROMPT with "{sources}" replaced by
    ", ".join(enabled_sources(cfg)) (or "none") and "{notes}" by source_notes(cfg)}, {"role": "user", "content": question}].
    """
    src = ", ".join(enabled_sources(cfg)) if enabled_sources(cfg) else "none"
    return [
        {"role": "system", "content": PLAN_PROMPT.replace("{sources}", src).replace("{notes}", source_notes(cfg))},
        {"role": "user", "content": question},
    ]


_PUBMED_HOSTS = ("pubmed", "pubmed.gov", "pubmed.ncbi.nlm.nih.gov", "ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov")


def text_search(item: str, allowed: list[str]) -> dict | None:
    """A search the model wrote as text ("terms site:rivm.nl", "terms site:pubmed.gov", "terms") as a plan item.
    site:<a source's domain> -> that site; a PubMed host, or no site -> pubmed (else the web); other sites -> the web.
    None when the source it lands on is not allowed or no terms are left."""
    m = re.search(r"\bsite:(\S+)", item)
    query = re.sub(r"\bsite:\S+", " ", item)
    query = re.sub(r"\s+", " ", query).strip().strip('"').strip()
    site = m.group(1).lower().strip("/").removeprefix("www.") if m else ""
    if site in _PUBMED_HOSTS or not site:
        source = "pubmed" if "pubmed" in allowed else "web"
    elif "site:" + site in allowed:
        source = "site:" + site
    else:
        source = "web"
    if source not in allowed or not query or (not m and len(query.split()) < 2):
        return None                                   # a lone word without a site is more likely junk than a search
    return {"source": source, "query": query}


def parse_plan(text: str, cfg: dict, question: str = "") -> list[dict]:
    r"""The searches in the model's plan (SPEC §13.2 step 1).
      allowed = enabled_sources(cfg); t = text stripped
      if there is a ``` fence (re.search(r"```(?:json)?\s*(.*?)```", t, re.S)): t = its inside; else t = from the first "["
        to the last "]" when both exist
      json.loads(t) (ValueError -> []); for each dict item: source = str(item["source"]).strip().lower(),
        query = str(item["query"]).strip()[:200]; keep it when source in allowed and query; stop at MAX_SEARCHES
      nothing kept and "pubmed" in allowed and question.strip() -> [{"source": "pubmed", "query": question.strip()[:200]}]
    Tests: test_step_research.py::test_parse_plan
    """
    allowed = enabled_sources(cfg)
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1)
    else:
        first_bracket = t.find("[")
        last_bracket = t.rfind("]")
        first_brace = t.find("{")
        last_brace = t.rfind("}")
        if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
            if first_brace != -1 and last_brace != -1:
                t = t[first_brace:last_brace + 1]
            else:
                t = ""
        elif first_bracket != -1 and last_bracket != -1:
            t = t[first_bracket:last_bracket + 1]
        else:
            t = ""
    try:
        items = json.loads(t)
    except ValueError:
        items = []
    if isinstance(items, dict):
        searches = items.get("searches")
        items = searches if isinstance(searches, list) else []
    elif not isinstance(items, list):
        items = []
    result = []
    for item in items:
        if isinstance(item, str):
            item = text_search(item, allowed)
        if not isinstance(item, dict):
            continue
        source = str(item.get("source", "")).strip().lower()
        query = str(item.get("query", "")).strip()[:200]
        if source not in allowed or not query:
            continue
        entry = {"source": source, "query": query}
        if source == "pubmed" and isinstance(item.get("mesh"), list):
            heads = [str(m).strip()[:80] for m in item["mesh"] if str(m).strip()]
            if heads:
                entry["mesh"] = heads[:4]
        result.append(entry)
        if len(result) >= MAX_SEARCHES:
            break
    if not result and "pubmed" in allowed and question.strip():
        result.append({"source": "pubmed", "query": question.strip()[:200]})
    return result


def plan_about(text: str) -> str:
    r"""The plan's "about" sentence (SPEC §15.1), "" when there is none.
      t = text stripped (None counts as ""); a ``` fence (re.search(r"```(?:json)?\s*(.*?)```", t, re.S)) -> its inside
      from the first "{" to the last "}" (none -> ""); json.loads (ValueError -> ""); not a dict, or "about" not a str -> ""
      return " ".join(about.split())[:300]
    Tests: test_step_flow.py::test_plan_object_and_about
    """
    t = text.strip() if text else ""
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1)
    first = t.find("{")
    last = t.rfind("}")
    if first != -1 and last != -1:
        t = t[first:last + 1]
    else:
        return ""
    try:
        obj = json.loads(t)
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    about = obj.get("about")
    if not isinstance(about, str):
        return ""
    return " ".join(about.split())[:300]


def label(step: dict) -> str:
    r"""The phase label for one planned search: 'Searching PubMed for "<query[:80]>"…' for pubmed, 'Searching the web for …'
    for web, 'Searching <domain> for …' for "site:<domain>".
    Tests (E07): test_step_research.py::test_helpers
    """
    q = step["query"][:80]
    if step["source"] == "pubmed":
        return f'Searching PubMed for "{q}"…'
    elif step["source"] == "web":
        return f'Searching the web for "{q}"…'
    else:
        domain = step["source"].removeprefix("site:")
        return f'Searching {domain} for "{q}"…'


async def gather(plan: list[dict], cfg: dict, client: Any, searxng_url: str, t: Any = tools,
                 on_step: Callable[[dict], Any] | None = None) -> tuple[list[dict], list[dict]]:
    r"""Run the plan: (sources, trail), SPEC §13.2 step 2, §14.1-14.2, §15.2. `t` has mesh_check,
    pubmed_search, web_search, pmc_id, pmc_text and fetch_page (tools or fakes).
      pub = the first enabled pubmed card of cfg["sources"] (or None); filters = pub["filters"] or None (None without a card)
      add(title, url, kind, meta, text, type_=None, site=None): skip when MAX_SOURCES sources exist or the url is already
        a source; else append {"n": len(sources)+1, "title": title or url, "url", "kind", "meta", "text": text[:SOURCE_CHARS],
        "type": type_, "site": site}   (every source has the keys "type" and "site")
      step(s): append s to trail; call on_step(s) when given (await it when it returns a coroutine)
      articles(res): per article a: meta = " · ".join of the non-empty a.get("type"), a.get("journal"), a.get("year");
        add(a["title"], a["url"], "pubmed", meta, a.get("abstract", ""), type_=a.get("type"))
      for each item {"source", "query" (q), "mesh"?} of the plan:
        pubmed: mesh = await t.mesh_check(client, item["mesh"]) when the item has a non-empty "mesh", else [] (no call)
          info = {}; res = await t.pubmed_search(client, q, filters, n=PUBMED_N, mesh=mesh, info=info)
          tools.ToolError e -> step {"kind": "search", "source": "PubMed", "query": q, "found": 0, "url": None, "error": str(e)}, next item
          else step {"kind": "search", "source": "PubMed", "query": q, "found": len(res),
                     "url": PUBMED_WEB + quote_plus(info.get("term") or q), "mesh": mesh, "translation": info.get("translation", "")}
          and articles(res)
          broader (§15.2): when len(res) < MIN_FOUND and (filters or mesh): info = {}; res = await t.pubmed_search(client, q, None,
            n=PUBMED_N, mesh=[], info=info); the same two kinds of step as above, each with "broader": True (the found step with
            "mesh": []); then articles(res)
        "site:<d>" or "web" (d = None for web): res = await t.web_search(client, searxng_url, q, site=d)
          ToolError -> the error step with "source": d or "the web"; else step {"kind": "search", "source": d or "the web",
          "query": q, "found": len(res), "url": None}
          for the first PAGES_PER_SEARCH results r (stop when MAX_SOURCES sources exist):
            pmc = t.pmc_id(r["url"]); page = await t.pmc_text(client, pmc) when pmc, else await t.fetch_page(client, r["url"],
              allowed=(lambda h: tools.within(h, d)) for a site, None for web)
            ToolError e -> step {"kind": "open", "title": r.get("title") or r["url"], "url": r["url"], "error": str(e)}, next result
            else step {"kind": "open", "title": page["title"], "url": page["url"]};
              add(page["title"], page["url"], "page", urlsplit(page["url"]).hostname or "", page["text"], site=d)
    Tests: test_step_research.py::test_gather, ::test_gather_caps_sources, test_step_clear.py::test_gather_mesh_types_and_sites,
      test_step_flow.py::test_gather_broadens_and_reads_pmc
    """
    sources: list[dict] = []
    trail: list[dict] = []
    seen_urls: set[str] = set()

    pub = None
    for s in cfg.get("sources", []):
        if s.get("kind") == "pubmed" and s.get("enabled", True):
            pub = s
            break
    filters = pub["filters"] if pub else None
    if filters is None:
        filters = None

    async def step(s: dict) -> None:
        trail.append(s)
        if on_step is not None:
            result = on_step(s)
            if inspect.isawaitable(result):
                await result

    def add(title: str, url: str, kind: str, meta: str, text: str,
            type_: str | None = None, site: str | None = None) -> None:
        if len(sources) >= MAX_SOURCES or url in seen_urls:
            return
        seen_urls.add(url)
        sources.append({
            "n": len(sources) + 1,
            "title": title or url,
            "url": url,
            "kind": kind,
            "meta": meta,
            "text": text[:SOURCE_CHARS],
            "type": type_,
            "site": site,
        })

    def articles(res: list[dict], broad: bool = False) -> None:
        for a in res:
            parts = [p for p in (a.get("type"), a.get("journal"), a.get("year")) if p]
            meta = " · ".join(parts)
            add(a["title"], a["url"], "pubmed", meta, a.get("full") or a.get("abstract", ""), type_=a.get("type"))
            if broad and sources and sources[-1]["url"] == a["url"]:
                sources[-1]["broad"] = True     # from the search without filters and MeSH: checked by on_topic

    for item in plan:
        source = item["source"]
        q = item["query"]

        if source == "pubmed":
            # Resolve MeSH headings
            mesh = []
            if item.get("mesh"):
                mesh = await t.mesh_check(client, item["mesh"])

            info: dict = {}
            try:
                res = await t.pubmed_search(client, q, filters, n=PUBMED_N, mesh=mesh, info=info)
            except tools.ToolError as e:
                await step({"kind": "search", "source": "PubMed", "query": q, "found": 0, "url": None, "error": str(e)})
                continue

            await step({"kind": "search", "source": "PubMed", "query": q, "found": len(res),
                  "url": PUBMED_WEB + quote_plus(info.get("term") or q),
                  "mesh": mesh, "translation": info.get("translation", "")})
            articles(res)

            # Broader search
            if len(res) < MIN_FOUND and (filters or mesh):
                info2: dict = {}
                try:
                    res2 = await t.pubmed_search(client, q, None, n=PUBMED_N, mesh=[], info=info2)
                except tools.ToolError as e:
                    await step({"kind": "search", "source": "PubMed", "query": q, "found": 0,
                          "url": None, "error": str(e), "broader": True})
                    continue
                term_or_q = info2.get("term") or q
                await step({"kind": "search", "source": "PubMed", "query": q, "found": len(res2),
                      "url": PUBMED_WEB + quote_plus(term_or_q),
                      "mesh": [], "translation": info2.get("translation", ""), "broader": True})
                articles(res2, broad=True)

        else:
            # site:<d> or web
            domain = source.removeprefix("site:") if source.startswith("site:") else None
            source_label = domain or "the web"

            try:
                res = await t.web_search(client, searxng_url, q, site=domain)
            except tools.ToolError as e:
                await step({"kind": "search", "source": source_label, "query": q, "found": 0, "url": None, "error": str(e)})
                continue

            await step({"kind": "search", "source": source_label, "query": q, "found": len(res), "url": None})

            for r in res[:PAGES_PER_SEARCH]:
                if len(sources) >= MAX_SOURCES:
                    break
                pmc = t.pmc_id(r.get("url", ""))
                if pmc:
                    try:
                        page = await t.pmc_text(client, pmc)
                    except tools.ToolError as e:
                        await step({"kind": "open", "title": r.get("title") or r["url"], "url": r["url"], "error": str(e)})
                        continue
                else:
                    allowed = (lambda h, d=domain: tools.within(h, d)) if domain else None
                    try:
                        page = await t.fetch_page(client, r["url"], allowed=allowed, read_pdf=pdf_reader(q))
                    except tools.ToolError as e:
                        await step({"kind": "open", "title": r.get("title") or r["url"], "url": r["url"], "error": str(e)})
                        snip = (r.get("snippet") or "").strip()
                        if domain and len(snip) >= 80 and REFUSED.search(str(e)):    # a site that refuses readers: the search's summary
                            add(r.get("title") or r["url"], r["url"], "page",
                                (urlsplit(r["url"]).hostname or "") + " · search summary", snip, site=domain)
                        continue

                title = page["title"]
                if title.lower().endswith(".pdf"):           # a PDF has only its file name
                    title = r.get("title") or title
                await step({"kind": "open", "title": title, "url": page["url"]})
                add(title, page["url"], "page", urlsplit(page["url"]).hostname or "",
                    focus(page.get("full") or page["text"], q), site=domain,
                    type_=PUBLICATION if domain and is_publication(title, page["url"]) else None)

    return sources, trail


REFUSED = re.compile(r"answered 40[13]|bot check")
PUBLICATION = "Publication"      # the type of a page on a source's website that is no guideline or medicine text
_PUBLICATION = re.compile(r"\bntog\b|ntog_|themanummer|tijdschrift|magazine|nieuwsbrief|newsletter|notulen|jaarverslag|annual[ _-]report|"
                          r"persbericht|press[ _-]release|/news/|/nieuws/|minutes[ _-](of|prac|chmp|meeting)\b", re.I)


def is_publication(title: str, url: str) -> bool:
    """A journal, news item or minutes on the website of a guideline maker: worth reading, but not their guideline."""
    return bool(_PUBLICATION.search(title) or _PUBLICATION.search(urlsplit(url).path))


def join_wrapped(text: str) -> str:
    """A PDF's text with the words that were split at the end of a line in one piece. A word that is also written with its
    hyphen elsewhere in the text ("long-term") keeps it."""
    low = text.lower()

    def word(m: re.Match) -> str:
        a, b = m.group(1), m.group(2)
        return f"{a}-{b}" if f"{a}-{b}".lower() in low else a + b
    return re.sub(r"([^\W\d_]+)-[ \t]*\n[ \t]*([a-zà-ÿ]+)", word, text)


def pdf_reader(query: str) -> Callable:
    """Reads a PDF for a search: many pages, of which focus() keeps the part that fits."""
    async def read(data: bytes) -> str:
        return focus(join_wrapped(await pdfread.text_of(data, PDF_PAGES, PDF_CHARS)), query)
    return read


PIECE = 900


def pieces(paragraph: str) -> list[str]:
    """A long paragraph (a whole page, in a PDF) in pieces of about PIECE characters, cut where a line ends."""
    if len(paragraph) <= 2 * PIECE:
        return [paragraph]
    out, now = [], ""
    for line in paragraph.split("\n"):
        if now and len(now) + len(line) > PIECE:
            out.append(now)
            now = line
        else:
            now = f"{now}\n{line}" if now else line
    return out + [now]


def focus(text: str, query: str, limit: int = SOURCE_CHARS) -> str:
    """The parts of a long page that matter for a search, at most `limit` characters, in page order.

    Long pages (a Kompas drug text is ~36 000 characters) put the part you need (pregnancy, kidney function, dose)
    far down; the first `limit` characters would miss it. Paragraphs are scored by how many of the search's words
    (4+ letters) they contain, rare words counting more; the best ones and the 3 paragraphs after each (a section's body) are kept, plus the
    first paragraph. Gaps are marked with "…". Short texts, or no usable words, -> the start of the text.
    """
    if len(text) <= limit:
        return text
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 3}
    paras, goes_on = [], set()                       # goes_on: the pieces that continue the one before
    for p in re.split(r"\n\s*\n", text):
        for k, piece in enumerate(pieces(p.strip()) if p.strip() else []):
            if k:
                goes_on.add(len(paras))
            paras.append(piece)
    if not words or len(paras) < 2:
        return text[:limit]
    low = [p.lower() for p in paras]
    # a word on almost every paragraph ("ibuprofen" on the ibuprofen page) says little; a rare one ("zwangerschap") a lot
    weight = {w: math.log((len(paras) + 1) / (1 + sum(w in p for p in low))) for w in words}
    scores = [sum(weight[w] for w in words if w in p) for p in low]
    keep, size = {0}, len(paras[0])
    for i in sorted(range(len(paras)), key=lambda k: (-scores[k], k)):
        if scores[i] <= 0 or size >= limit * 0.9:
            break
        # in the middle of a long paragraph: also the piece before, which often names the subject
        for j in range(i - (i in goes_on), min(i + 4, len(paras))):
            if j not in keep and size + len(paras[j]) + 2 <= limit:
                keep.add(j)
                size += len(paras[j]) + 2
    out = ""
    prev = -1
    for j in sorted(keep):
        if prev != -1:
            out += "\n\n…\n\n" if j != prev + 1 else "\n" if j in goes_on else "\n\n"
        out += paras[j]
        prev = j
    return out[:limit]


def extract_messages(question: str, src: dict) -> list[dict]:
    r"""The messages that ask the model to read one source (SPEC §15.4):
      [{"role": "system", "content": EXTRACT_PROMPT},
       {"role": "user", "content": f"Question: {question}\n\nSource: {src['title']} ({src.get('meta') or src['url']})\n\n{src['text']}"}]
    Tests: test_step_flow.py::test_extract_messages_and_parse_quotes
    """
    return [
        {"role": "system", "content": EXTRACT_PROMPT},
        {"role": "user", "content": f"Question: {question}\n\nSource: {src['title']} ({src.get('meta') or src['url']})\n\n{src['text']}"},
    ]


def parse_quotes(text: str) -> list[str]:
    """The passages in the model's reply (see parse_reply), [] when it has none or could not be read."""
    return parse_reply(text)[0]


def parse_reply(text: str) -> tuple[list[str], bool]:
    r"""The passages in the model's reply (SPEC §15.4), [] when it has none.
      t = text stripped; a ``` fence -> its inside, stripped
      then t = from the first "{" to the last "}" when a "{" comes before any "[", else from the first "[" to the last "]"
      json.loads (ValueError -> []); items = obj["quotes"] (obj.get) for a dict, else obj; not a list -> []
      per item: skip non-strings; q = item.strip(), then .strip('"“”').strip(); keep it when it has 4+ words
        (len(re.findall(r"\w+", q)) >= 4) and is not kept already; stop at MAX_PASSAGES
    Tests: test_step_flow.py::test_extract_messages_and_parse_quotes
    """
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    first_bracket = t.find("[")
    last_bracket = t.rfind("]")
    first_brace = t.find("{")
    last_brace = t.rfind("}")
    if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
        if first_brace != -1 and last_brace != -1:
            t = t[first_brace:last_brace + 1]
        else:
            t = ""
    elif first_bracket != -1 and last_bracket != -1:
        t = t[first_bracket:last_bracket + 1]
    else:
        t = ""
    try:
        obj = json.loads(t)
    except ValueError:
        return [], False
    if isinstance(obj, dict):
        items = obj.get("quotes", obj)
    else:
        items = obj
    if not isinstance(items, list):
        return [], False
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, str):
            continue
        q = re.sub(r"\s+", " ", item.replace("\\n", " ")).strip().strip('"“”').strip()
        if len(re.findall(r"\w+", q)) < 4:
            continue
        if q in seen:
            continue
        seen.add(q)
        result.append(q)
        if len(result) >= MAX_PASSAGES:
            break
    return result, True


async def read_one(question: str, src: dict, settings: Any, complete: Callable) -> tuple[list[str], dict]:
    r"""Read one source: (passages, trail step), SPEC §15.4.
      step = {"kind": "read", "n", "title", "url"}; the model's reply is parsed (parse_reply; a reply that is no JSON is
      asked once more). Each passage that is not the source's title is made word for word with verify.fix_quote (exact,
      extended to the end of a cut word's sentence, or swapped for the near-identical span of the source).
      status: "used" (passages left), "unchecked" (passages came back but none is in the source), "not relevant" (the
      model found nothing), "unreadable" (no JSON twice), "error" (the model did not answer). "fixed" = how many
      passages were repaired.
    Tests: test_step_flow.py::test_read_one, test_step_live_fixes.py
    """
    step = {"kind": "read", "n": src["n"], "title": src["title"], "url": src["url"]}
    msgs = extract_messages(question, src)
    try:
        reply = await complete(settings, msgs)
        got, ok = parse_reply(reply)
        if not ok:
            reply = await complete(settings, msgs + [{"role": "assistant", "content": reply},
                                                     {"role": "user", "content": 'Answer with JSON only: {"quotes": [...]}.'}])
            got, ok = parse_reply(reply)
    except (gateway.Busy, gateway.GatewayError):
        return [], {**step, "quotes": 0, "status": "error"}
    found: list[str] = []
    fixed = 0
    for q in got:
        if verify.is_title(q, src.get("title") or "") and verify.normalize(src["text"]) != verify.normalize(src["title"]):
            continue
        f, how = verify.fix_quote(q, src["text"])
        if f and f not in found and len(re.findall(r"\w+", f)) >= 4:
            found.append(f)
            fixed += how != "exact"
    status = "used" if found else "unchecked" if got else "not relevant" if ok else "unreadable"
    out = {**step, "quotes": len(found), "status": status}
    if fixed:
        out["fixed"] = fixed
    return found, out


_STOP = {"with", "from", "that", "this", "what", "when", "which", "their", "there", "about", "into", "after", "before",
         "voor", "tijdens", "zijn", "wordt", "welke", "wanneer", "therapy", "treatment", "patients", "effect", "effects"}


def on_topic(src: dict, item: dict) -> bool:
    """A cheap check before the model reads a PubMed hit from the broader search (no filters, no MeSH), where unrelated
    papers come from (SPEC §15.4): does its title or abstract share at least one of
    the search's own words (4+ letters, compared on their first 5 letters, common words left out)? A hit that shares
    none (a Vibrio cholerae paper for a bladder infection question) is skipped as "off topic". Websites and files
    always pass: their search chose them."""
    if src.get("kind") != "pubmed" or not src.get("broad"):
        return True
    words = re.findall(r"[a-zà-ÿ0-9]{4,}", (item.get("query") or "").lower())
    stems = {w[:5] for w in words if w not in _STOP}
    if not stems:
        return True
    hay = (src.get("title", "") + " " + (src.get("text") or "")[:3000]).lower()
    return any(st in hay for st in stems)


def followup_messages(question: str, cfg: dict, trail: list[dict]) -> list[dict]:
    r"""The messages for one more round of searches (SPEC §15.5):
      src = ", ".join(enabled_sources(cfg)) or "none"
      done = one line f"- {s['source']}: {s['query']} ({s['found']} found)" per trail step of kind "search"
      used = the number of trail steps of kind "read" with status "used"
      [{"role": "system", "content": FOLLOWUP_PROMPT with "{sources}" replaced by src},
       {"role": "user", "content": f"Question: {question}\n\nSearches so far:\n" + "\n".join(done) + f"\n\nUseful sources found: {used}"}]
    Tests: test_step_flow.py::test_followup_and_passages
    """
    src = ", ".join(enabled_sources(cfg)) or "none"
    done = [f"- {s['source']}: {s['query']} ({s['found']} found)" for s in trail if s.get("kind") == "search"]
    used = sum(1 for s in trail if s.get("kind") == "read" and s.get("status") == "used")
    return [
        {"role": "system", "content": FOLLOWUP_PROMPT.replace("{sources}", src) + source_notes(cfg)},
        {"role": "user", "content": f"Question: {question}\n\nSearches so far:\n" + "\n".join(done) + f"\n\nUseful sources found: {used}"},
    ]


RANKS = {"Guideline": 1, "Meta-analysis": 2, "Systematic review": 2, "RCT": 3}


def rank(src: dict) -> float:
    r"""A source's group for `order` (SPEC §14.2), lower comes first: the user's own files and guideline sites 0,
    medicine sites 0.5, then PubMed by type (RANKS: guidelines 1, reviews 2, RCTs 3, other 4), patient information
    sites 4.5, other web pages 5.
    Tests: test_step_clear.py::test_order
    """
    if src.get("kind") == "file":
        return 0
    if src.get("kind") == "page":
        if not src.get("site"):
            return 5
        if src.get("type") == PUBLICATION:
            return 4.2
        g = profiles.group_of({"kind": "website", "domain": src["site"]})
        return {"medicines": 0.5, "patients": 4.5}.get(g, 0)
    return RANKS.get(src.get("type") or "", 4)


def order(sources: list[dict]) -> list[dict]:
    r"""The sources sorted by rank (a stable sort: the same rank keeps its order), as new dicts
    ({**s, "n": i + 1}) numbered from 1; the input list and its dicts stay unchanged.
    Tests: test_step_clear.py::test_order
    """
    return [{**s, "n": i + 1} for i, s in enumerate(sorted(sources, key=rank))]


def evidence_messages(question: str, sources: list[dict], cfg: dict) -> list[dict]:
    r"""The answer call's messages (SPEC §13.2 step 4).
      pack = "\n\n".join(f"[{n}] {title} ({meta or url})\n{text}" per source)
      system = RULES, plus "\n\nExtra instructions from the user:\n" + cfg["instructions"].strip() when not empty
      return [{"role": "system", "content": system}, {"role": "user", "content": f"Sources:\n\n{pack}\n\nQuestion: {question}"}]
    """
    def src_block(s: dict) -> str:
        meta_or_url = s.get("meta") or s["url"]
        head = f"[{s['n']}] {s['title']} ({meta_or_url})"
        if s.get("passages"):
            passage_lines = "\n".join(f'- "{p}"' for p in s["passages"])
            return f"{head}\n{passage_lines}"
        return f"{head}\n{s['text']}"

    pack = "\n\n".join(src_block(s) for s in sources)
    extra = cfg.get("instructions", "")
    lang = answer_language(question)
    system = RULES + f"\n\nThe question is in {lang}: write the whole answer, headings included, in {lang}, " \
                     "even when the sources are in another language (only the quotes stay in the source's language)."
    system += "\n\nWhat each source is: " + "; ".join(f"[{s['n']}] {source_kind(s)}" for s in sources) + "."
    if extra and extra.strip():
        system += "\n\nExtra instructions from the user:\n" + extra.strip()
    return [{"role": "system", "content": system}, {"role": "user", "content": f"Sources:\n\n{pack}\n\nQuestion: {question}"}]


def source_kind(s: dict) -> str:
    """What a source is, in words for the model: guideline, medicine information, study, patient information, the
    user's file, web page."""
    if s.get("kind") == "file":
        return "the user's own document"
    if s.get("kind") == "page":
        if not s.get("site"):
            return "web page"
        if s.get("type") == PUBLICATION:
            return f"an article, news item or minutes on {s['site']}, NOT a guideline"
        g = profiles.group_of({"kind": "website", "domain": s["site"]})
        return {"guidelines": "guideline", "medicines": "medicine information",
                "patients": "patient information"}.get(g, "website")
    return f"study ({s['type']})" if s.get("type") else "study"


_BQ_QUOTE = re.compile(r'^\s*["“„](.+?)["”]\s*(\[\d+(?:\s*[,;]\s*\d+)*\])\s*\.?\s*$', re.S)
_HEAD_COLON = re.compile(r"^(#{1,6})\s*([^:\n]{2,60}?)\s*:.*$", re.M)


_DIFFER = re.compile(r"\s*\**⚠️?[ \t]*\**(?:Sources differ|Bronnen verschillen)\**[ \t]*:?[ \t]*\**[ \t]*", re.I)


def differ_line(text: str, lang: str) -> str:
    """The model's "sources differ" warning as a paragraph of its own (the page makes that a box), in the answer's language."""
    name = "Bronnen verschillen" if lang.startswith("Dutch") else "Sources differ"
    parts = re.split(r"(```[\s\S]*?(?:```|$))", text)                    # code stays as it is
    return "".join(p if i % 2 else _DIFFER.sub(lambda m: ("\n\n" if p[:m.start()].strip() else "") + f"⚠ {name}: ", p)
                   for i, p in enumerate(parts))


HEADINGS = (("Short answer", "Kort antwoord"), ("Dutch guidelines", "Nederlandse richtlijnen"), ("Studies", "Onderzoek"),
            ("Dosing and special groups", "Dosering en bijzondere groepen"), ("Strength of the evidence", "Sterkte van het bewijs"))


def plain_headings(text: str, lang: str) -> str:
    """A section's name only once: "## Short answer (in Dutch: Kort antwoord)" -> the name in the answer's language."""
    for pair in HEADINGS:
        a, b = map(re.escape, pair)
        name = pair[lang.startswith("Dutch")]
        text = re.sub(rf"^(#{{1,6}})[ \t]*(?:{a}|{b})[ \t]*\((?:in (?:Dutch|English):?[ \t]*)?(?:{a}|{b})\)?[ \t]*(?=:|$)",
                      lambda m: f"{m.group(1)} {name}", text, flags=re.M | re.I)
    return text


_LATE_CITE = re.compile(r"([.!?])[ \t]*(\[\d+(?:\s*[,;]\s*\d+)*\](?:[ \t]*\[\d+(?:\s*[,;]\s*\d+)*\])*)(?=[ \t]|$)")


def tidy(answer_text: str, sources: list[dict], lang: str = "") -> tuple[str, int]:
    """The written answer made true to its sources before it is stored (SPEC §15.5): (text, removed).
    - A heading the model wrote with its instruction after a colon ("## Short answer: two or three sentences.") keeps
      only its name.
    - Each blockquote that is one quote and its [n]: the quote is made word for word with verify.fix_quote against the
      cited sources (cut words run on to the end of the sentence, near-identical quotes become the exact span). A
      quote that is in none of them, or is a source's title, is taken out; `removed` counts them.
    - With `lang`: the "sources differ" warning on its own line, in that language (differ_line), and
      headings without their translation in brackets (plain_headings).
    - A [n] behind the full stop moves in front of it, so that the check sees which sentence it belongs to.
    Code blocks are left alone."""
    if lang:
        answer_text = plain_headings(differ_line(answer_text, lang), lang)
    text = _HEAD_COLON.sub(lambda m: f"{m.group(1)} {m.group(2).strip()}", answer_text)
    by_n = {int(s["n"]): s for s in sources}
    lines = text.split("\n")
    out: list[str] = []
    removed = 0
    i, in_code = 0, False
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            in_code = not in_code
        if in_code or not line.lstrip().startswith(">"):
            # "... asleep. [2]" -> "... asleep [2].", or the check would call the sentence uncited
            out.append(line if in_code else _LATE_CITE.sub(r" \2\1", line))
            i += 1
            continue
        block = []
        while i < len(lines) and lines[i].lstrip().startswith(">"):
            block.append(lines[i])
            i += 1
        inner = " ".join(b.lstrip()[1:].strip() for b in block).strip()
        m = _BQ_QUOTE.match(inner)
        if not m:
            out.extend(block)
            continue
        quote, cites = m.group(1), m.group(2)
        fixed = None
        for n in verify.cites_in(cites):
            src = by_n.get(n)
            if not src or verify.is_title(quote, src.get("title") or ""):
                continue
            f, _ = verify.fix_quote(quote, src.get("text") or "")
            if f:
                fixed = f
                break
        if fixed is None:
            removed += 1
            if (not out or not out[-1].strip()) and i < len(lines) and not lines[i].strip():
                i += 1                                       # no double blank line where the quote was
            continue
        out.append(f'> "{fixed}" {cites}')
    return "\n".join(out), removed


FILE_RULES = ("Answer the question about the user's file below only from that file, in the language of the question, "
              "in Markdown. Cite it with its number, like [1]; when exact words matter, quote them in a blockquote "
              'like > "exact words" [1]. Do not add facts that are not in the file.')


def file_messages(question: str, sources: list[dict]) -> list[dict]:
    """The answer call when the question is about the attached file itself: the file is the only source."""
    pack = "\n\n".join(f"[{s['n']}] {s['title']}\n{s['text']}" for s in sources)
    return [{"role": "system", "content": FILE_RULES},
            {"role": "user", "content": f"File:\n\n{pack}\n\nQuestion: {question}"}]


def public_sources(sources: list[dict]) -> list[dict]:
    r"""Sources as the page gets them: per source {n, title, url, kind, meta} plus "quote": tools._cut(text); never "text".
    Tests (E10): test_step_research.py::test_evidence_messages_and_public_sources
    """
    result = []
    for s in sources:
        out = {k: s[k] for k in ("n", "title", "url", "kind", "meta") if k in s}
        if s.get("passages"):
            out["quote"] = tools._cut("\n".join(s["passages"]))
        else:
            out["quote"] = tools._cut(s.get("text", ""))
        out["type"] = s.get("type")
        out["site"] = s.get("site")
        result.append(out)
    return result


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _phase(name: str, text: str) -> str:
    return _sse("phase", {"phase": name, "label": text})


def _site_first(plan: list[dict]) -> list[dict]:
    return sorted(plan, key=lambda i: 0 if i["source"].startswith("site:") else 1 if i["source"] == "pubmed" else 2)


DOC_PARTS = 3
_FILE_BLOCK = re.compile(r"\n\nFile (.+?):\n(`{3,})\n(.*?)\n\2(?=\n\nFile .+?:\n`{3,}\n|\Z)", re.S)


def split_files(content: str) -> tuple[str, list[dict]]:
    r"""A user message's typed text and its attached files (SPEC §16.2): the blocks files.attach_block made at the end.
      blocks = _FILE_BLOCK.finditer(content) after the first "\n\nFile " that starts such a block; typed = the text before
      the first block, stripped; files = [{"name": group 1, "text": group 3}] in order. No block -> (content.strip(), []).
    Tests: test_step_files.py::test_split_files
    """
    blocks = list(_FILE_BLOCK.finditer(content))
    if not blocks:
        return (content.strip(), [])
    typed = content[:blocks[0].start()].strip()
    files = [{"name": m.group(1), "text": m.group(3)} for m in blocks]
    return (typed, files)


_ABOUT_FILE = re.compile(r"\b(this|the|attached|my|deze|dit|het|bijgevoegde|mijn)\s+(file|document|text|notes|pdf|bestand|"
                         r"tekst|aantekeningen|verslag)\b|\b(summari[sz]e|samenvat\w*|vat\b.*\bsamen)", re.I)


def about_the_file(question: str) -> bool:
    """True when a question asks about the attached file itself ("Summarise this file", "Vat dit document samen")."""
    return bool(_ABOUT_FILE.search(question or ""))


def file_sources(files: list[dict]) -> list[dict]:
    r"""Attached files as sources (SPEC §16.2), in order. Per file: parts = up to DOC_PARTS pieces of text:
      rest = the text stripped; while rest and fewer than DOC_PARTS parts: when len(rest) <= SOURCE_CHARS take it all;
      else cut = rest[:SOURCE_CHARS]; at = cut.rfind("\n\n"), else cut.rfind("\n"); when at >= SOURCE_CHARS - 1000
      cut = cut[:at]; take cut.strip() and rest = rest[len(cut):].strip()
      each part -> {"title": name when 1 part, else f"{name} (part {i} of {k})", "url": "", "kind": "file",
                    "meta": "Your file", "text": part, "type": None, "site": None}
    Tests: test_step_files.py::test_file_sources
    """
    result = []
    for f in files:
        name = f["name"]
        rest = f["text"].strip()
        parts = []
        while rest and len(parts) < DOC_PARTS:
            if len(rest) <= SOURCE_CHARS:
                parts.append(rest)
                break
            cut = rest[:SOURCE_CHARS]
            at = cut.rfind("\n\n")
            if at < 0:
                at = cut.rfind("\n")
            if at >= SOURCE_CHARS - 1000:
                cut = cut[:at]
            parts.append(cut.strip())
            rest = rest[len(cut):].strip()
        if not parts:
            continue
        k = len(parts)
        for i, part in enumerate(parts, 1):
            title = name if k == 1 else f"{name} (part {i} of {k})"
            result.append({
                "title": title, "url": "", "kind": "file", "meta": "Your file",
                "text": part, "type": None, "site": None,
            })
    return result


async def investigate(question: str, cfg: dict, settings: Any, complete: Callable, t: Any = tools,
                      stop: asyncio.Event | None = None, out: dict | None = None,
                      files: list[dict] | None = None) -> AsyncIterator[str]:
    r"""The research stages as SSE text (SPEC §15.1-15.5); the results go into `out`.
      out = out or {}; trail, candidates, used = [], [], []; done_q = set() of (source, query.lower()); out.update(used=used, trail=trail)
      note(step): append it to trail and return _sse("trail", {"step": step})   (yield what it returns)
      yield _phase("thinking", "Understanding the question…")
      plan_text = await complete(settings, plan_messages(question, cfg)) (gateway.Busy/GatewayError -> ""); plan = parse_plan(plan_text, cfg, question)
      yield note({"kind": "plan", "about": plan_about(plan_text), "queries": [i["query"] for i in plan],
                  "mesh": [m for i in plan for m in i.get("mesh", [])]})
      async with httpx.AsyncClient() as client: for rnd in 1..MAX_ROUNDS:
        new = []
        for item in _site_first(plan): stop set -> break; skip it when its (source, query.lower()) is in done_q, else add it;
          yield _phase("searching", label(item)); got, steps = await gather([item], cfg, client, settings.SEARXNG_URL, t);
          yield note(s) per step; per src of got: when fewer than MAX_SOURCES candidates and its url is not a candidate yet:
          src = {**src, "n": len(candidates) + 1}; append it to candidates and to new
        for i, src in enumerate(new, 1): stop set -> break; yield _phase("reading", f"Reading {i} of {len(new)}: {src['title'][:60]}…");
          quotes, st = await read_one(question, src, settings, complete); yield note(st); quotes -> used.append({**src, "passages": quotes})
        len(used) >= MIN_USED, rnd == MAX_ROUNDS or stop set -> break
        yield _phase("thinking", "Looking further with other words…")
        more = await complete(settings, followup_messages(question, cfg, trail)) (Busy/GatewayError -> break)
        plan = [i for i in parse_plan(more, cfg) if (i["source"], i["query"].lower()) not in done_q]; empty -> break
        yield note({"kind": "plan", "about": plan_about(more), "queries": [...], "mesh": [...], "round": rnd + 1})   (as above)
      at the end, after the rounds: used[:] = [{**s, "n": i + 1} for i, s in enumerate(order(used)[:MAX_USED])]   (change `used` in place: out holds it)
    Tests: test_step_flow.py::test_investigate_two_rounds, ::test_investigate_enough_in_one_round_and_stop
    """
    if out is None:
        out = {}
    trail: list[dict] = []
    candidates: list[dict] = []
    used: list[dict] = []
    done_q: set[tuple[str, str]] = set()
    out.update(used=used, trail=trail)

    def note(step: dict) -> str:
        trail.append(step)
        return _sse("trail", {"step": step})

    yield _phase("thinking", "Understanding the question…")

    try:
        plan_text = await complete(settings, plan_messages(question, cfg))
    except (gateway.Busy, gateway.GatewayError):
        plan_text = ""
    plan = parse_plan(plan_text, cfg, question)

    yield note({"kind": "plan", "about": plan_about(plan_text),
                "queries": [i["query"] for i in plan],
                "mesh": [m for i in plan for m in i.get("mesh", [])]})

    # SPEC §16.2: the user's own files are read first, as sources
    for i, src in enumerate(files or [], 1):
        if stop and stop.is_set():
            break
        src = {**src, "n": len(candidates) + 1}
        candidates.append(src)
        yield _phase("reading", f"Reading {'your document' if src.get('meta') == 'Your document' else 'your file'} {src['title'][:60]}…")
        quotes, st = await read_one(question, src, settings, complete)
        yield note(st)
        if quotes:
            used.append({**src, "passages": quotes})

    async with inside.web(settings) as client:
        for rnd in range(1, MAX_ROUNDS + 1):
            new: list[dict] = []
            for item in _site_first(plan):
                if stop and stop.is_set():
                    break
                src_key = (item["source"], item["query"].lower())
                if src_key in done_q:
                    continue
                done_q.add(src_key)
                yield _phase("searching", label(item))
                got, steps = await gather([item], cfg, client, settings.SEARXNG_URL, t)
                for s in steps:
                    yield note(s)
                for src in got:
                    if len(candidates) < MAX_SOURCES and src.get("url") not in {c["url"] for c in candidates}:
                        src = {**src, "n": len(candidates) + 1, "text": (src.get("text") or "").replace("\\n", "\n"),
                               "_item": item}
                        candidates.append(src)
                        new.append(src)
            for i, src in enumerate(new, 1):
                if stop and stop.is_set():
                    break
                item = src.pop("_item", {})
                if not on_topic(src, item):
                    yield note({"kind": "read", "n": src["n"], "title": src["title"], "url": src["url"],
                                "quotes": 0, "status": "off topic"})
                    continue
                yield _phase("reading", f"Reading {i} of {len(new)}: {src['title'][:60]}…")
                quotes, st = await read_one(question, src, settings, complete)
                yield note(st)
                if quotes:
                    used.append({**src, "passages": quotes})
            if len(used) >= MIN_USED or rnd == MAX_ROUNDS or (stop and stop.is_set()):
                break
            yield _phase("thinking", "Looking further with other words…")
            try:
                more = await complete(settings, followup_messages(question, cfg, trail))
            except (gateway.Busy, gateway.GatewayError):
                break
            plan = [i for i in parse_plan(more, cfg)
                    if (i["source"], i["query"].lower()) not in done_q]
            if not plan:
                break
            yield note({"kind": "plan", "about": plan_about(more),
                        "queries": [i["query"] for i in plan],
                        "mesh": [m for i in plan for m in i.get("mesh", [])],
                        "round": rnd + 1})

    used[:] = [{**s, "n": i + 1} for i, s in enumerate(order(used)[:MAX_USED])]


async def run_evidence(db: Any, settings: Any, chat: dict, think: bool, *,
                       stream: Callable = gateway.stream_chat, complete: Callable = gateway.complete,
                       t: Any = tools, clock: Callable[[], float] = time.monotonic,
                       stop: asyncio.Event | None = None) -> AsyncIterator[str]:
    r"""One Clear Source answer as SSE text (SPEC §13.2, the event order there). The user's message is already stored.
      question = the last user message of the chat; cfg = profiles.config(db, username, profile)
      yield _phase("reading", "Reading your question…"); yield _phase("thinking", "Choosing search terms…")
      plan_text = await complete(settings, plan_messages(question, cfg)) (gateway.Busy/GatewayError -> ""); plan = parse_plan(...)
      async with httpx.AsyncClient() as client: per item: yield _phase("searching", label(item)); got, steps = await gather([item],
        cfg, client, settings.SEARXNG_URL, t); yield _sse("trail", {"step": s}) per step (and keep the trail); add got to
        sources renumbered from 1 (skip a url already there, max MAX_SOURCES); stop when `stop` is set
      lang = "nl" if looks_dutch(question) else "en"; stopped, tokens, tps = False, 0, None
      no sources: text = NO_EVIDENCE[lang]; yield _phase("writing", "Writing the answer…"); yield the text as one delta;
        report = None; db.add_message(..., text, tokens=0, sources=[], trail=trail, verify=None)
      else: yield _phase("reading", f"Reading {n} sources…") and _phase("summarising", f"Building the answer from {n} sources…");
        stream(settings, evidence_messages(...), think) (no tools): reasoning -> _sse("thinking", {"text"}), collect it, note
        when it started; content -> first time _phase("writing", "Writing the answer…"), then _sse("delta", {"text"}); usage ->
        keep; stop set -> stopped = True, break. Busy/GatewayError -> _sse("error", {"error": "The model could not answer.",
        "status": ...}) and return.
        report = verify.check(text, sources); yield _sse("verify", {"report": report}); tokens/tps as in answer.py;
        db.add_message(..., sources=public_sources(sources), trail=trail, verify=report, thinking=..., thought_s=seconds from
        the first reasoning chunk to the first content chunk or None); update_chat_usage when usage came
      title "New chat" -> db.update_chat_title(..., answer.make_title(question)) (import make_title inside the function)
      chat = db.get_chat(...); yield _sse("done", {"message_id", "tokens", "tps", "context": context.info(db, chat, settings),
        "title", "stopped", "sources": public_sources(sources), "trail", "verify": report})
    Tests: test_step_research.py::test_run_evidence_events_and_storage, ::test_run_evidence_nothing_found, ::test_run_evidence_flags_a_changed_quote
    """
    msgs = db.get_messages(chat["id"], chat["username"])
    question, attached = split_files(msgs[-1]["content"])          # SPEC §16.2
    cfg = profiles.config(db, chat["username"], chat["profile"])
    docs = [{"name": s["title"], "text": s.get("content") or ""} for s in cfg.get("sources", [])
            if s.get("enabled", True) and s["kind"] == "file" and (s.get("content") or "").strip()]
    own = [{**f, "meta": "Your document"} for f in file_sources(docs)] + file_sources(attached)
    out: dict = {}
    if attached and about_the_file(question):
        # a question about the attached file ("summarise this file"): the file is the only source, no search
        out["file_only"] = True
        out["used"] = [{**f, "n": i, "passages": []} for i, f in enumerate(file_sources(attached), 1)]
        out["trail"] = [{"kind": "read", "n": f["n"], "title": f["title"], "url": "", "quotes": 0, "status": "used"}
                        for f in out["used"]]
        for st in out["trail"]:
            yield _sse("trail", {"step": st})
    else:
        async for ev in investigate(question, cfg, settings, complete, t, stop, out, files=own):
            yield ev
    sources = out.get("used", [])
    trail = out.get("trail", [])

    lang = "nl" if looks_dutch(question) else "en"

    if not sources:
        text = NO_EVIDENCE[lang]
        down = sorted({str(st.get("source")) for st in trail if st.get("kind") == "search" and st.get("error")})
        if down:
            text += UNREACHABLE[lang].format(", ".join(down))
        yield _phase("writing", "Writing the answer…")
        yield _sse("delta", {"text": text})
        msg_id = db.add_message(chat["id"], "assistant", text, tokens=0,
                                sources=[], trail=trail, verify=None)
        if chat["title"] == "New chat":
            db.update_chat_title(chat["id"], chat["username"], answer.make_title(question))
        chat = db.get_chat(chat["id"], chat["username"])
        yield _sse("done", {"message_id": msg_id, "tokens": 0, "tps": None,
                            "context": context.info(db, chat, settings),
                            "title": chat["title"], "stopped": False,
                            "sources": [], "trail": trail, "verify": None})
        return

    yield _phase("writing", f"Writing the answer from {len(sources)} sources…")
    yield _sse("sources", {"sources": public_sources(sources)})   # the page makes [n] clickable while it writes

    stopped = False
    text = ""
    reasoning_text = ""
    th0 = None
    t0 = None
    usage = None
    tokens = 0
    agen = None

    try:
        msgs = file_messages(question, sources) if out.get("file_only") else evidence_messages(question, sources, cfg)
        agen = stream(settings, msgs, think)
        async for tag, val in agen:
            if stop and stop.is_set():
                stopped = True
                break
            if tag == "reasoning":
                if val:
                    if th0 is None:
                        th0 = clock()
                    reasoning_text += val
                    yield _sse("thinking", {"text": val})
            elif tag == "content":
                if t0 is None:
                    t0 = clock()
                text += val
                yield _sse("delta", {"text": val})
            elif tag == "usage":
                usage = val
    except (gateway.Busy, gateway.GatewayError) as e:
        msg = getattr(e, "message", "") or "The model could not answer."
        yield _sse("error", {"error": msg, "status": getattr(e, "status", 503 if isinstance(e, gateway.Busy) else 502)})
        return
    finally:
        if agen is not None:
            try:
                await agen.aclose()
            except Exception:
                pass

    clean, removed = tidy(text, sources, answer_language(question))
    if clean != text:
        text = clean
        yield _sse("replace", {"text": text})
    report = verify.check(text, sources)
    if removed:
        report["removed"] = removed
    yield _sse("verify", {"report": report})

    tokens = usage["completion_tokens"] if usage else tokens
    first = th0 if th0 is not None else t0                  # the thinking counts in the tokens, so in the time too
    tps = round(tokens / max(clock() - first, 0.001), 1) if first is not None else None

    msg_id = db.add_message(chat["id"], "assistant", text, tokens=tokens, tps=tps, stopped=stopped,
                            sources=public_sources(sources), trail=trail, verify=report,
                            thinking=reasoning_text,
                            thought_s=round(t0 - th0, 1) if th0 and t0 else None)
    if usage:
        db.reset_chat_usage(chat["id"])        # the sources of this answer are not sent again: used() counts what stays

    if chat["title"] == "New chat":
        db.update_chat_title(chat["id"], chat["username"], answer.make_title(question))

    chat = db.get_chat(chat["id"], chat["username"])
    yield _sse("done", {"message_id": msg_id, "tokens": tokens, "tps": tps,
                        "context": context.info(db, chat, settings),
                        "title": chat["title"], "stopped": stopped,
                        "sources": public_sources(sources), "trail": trail, "verify": report})
