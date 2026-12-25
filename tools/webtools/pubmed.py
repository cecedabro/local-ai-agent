"""Searching medical articles: PubMed, its subject headings (MeSH) and the free full texts of PubMed Central (PMC).

All three are services of the NCBI and are called through "E-utilities": esearch finds ids, esummary and efetch give the content.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
import xml.etree.ElementTree as ET

import httpx

from .errors import ToolError
from .pages import FULL_CHARS, PAGE_CHARS
from .pages import USER_AGENT as UA

PUBMED = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"       # tests point this at a pretend server
ABSTRACT_CHARS = 1200

# The filters an app can offer -> what PubMed calls them.
PUB_TYPES = {
    "systematic_review": "systematic[sb]",
    "meta_analysis": "meta-analysis[pt]",
    "rct": "randomized controlled trial[pt]",
    "guideline": "(guideline[pt] OR practice guideline[pt])",
    "review": "review[pt]",
}
LANGS = {"english": "english[la]", "dutch": "dutch[la]"}

# The NCBI allows 3 requests a second, or 10 with a free API key; more gives error 429. Every call goes through ncbi_get, which
# waits its turn and tries again. The time of the last call is shared by the whole process.
NCBI_KEY = os.environ.get("NCBI_API_KEY", "")
_ncbi_last = 0.0
_ncbi_locks: dict[int, asyncio.Lock] = {}                      # one lock per event loop: a lock cannot be used in two


async def ncbi_get(client: httpx.AsyncClient, path: str, params: dict, headers: dict | None = None,
                   timeout: float = 20, tries: int = 4) -> httpx.Response:
    """GET PUBMED + path, at most ~3 (or 10 with NCBI_API_KEY) a second, with up to `tries` tries on 429 and 5xx."""
    global _ncbi_last
    local = PUBMED.startswith(("http://127.", "http://localhost"))      # the tests' fake NCBI: no waiting
    gap = 0.0 if local else (0.12 if NCBI_KEY else 0.4)
    params = {**params, "tool": "dewdrop", **({"api_key": NCBI_KEY} if NCBI_KEY and not local else {})}
    lock = _ncbi_locks.setdefault(id(asyncio.get_running_loop()), asyncio.Lock())
    r = None
    for attempt in range(tries):
        async with lock:
            wait = _ncbi_last + gap - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await client.get(PUBMED + path, params=params, headers=headers, timeout=timeout)
            finally:
                _ncbi_last = time.monotonic()
        if r.status_code != 429 and r.status_code < 500:
            return r
        if attempt < tries - 1 and not local:
            try:
                delay = float(r.headers.get("Retry-After", ""))
            except ValueError:
                delay = 0.0
            await asyncio.sleep(min(max(delay, 1.0 * 2 ** attempt), 8.0))
    return r


# PubMed publication types -> the label shown on a source (SPEC §14.2), strongest first.
STUDY_TYPES = (
    ("Guideline", ("Practice Guideline", "Guideline")),
    ("Meta-analysis", ("Meta-Analysis",)),
    ("Systematic review", ("Systematic Review",)),
    ("RCT", ("Randomized Controlled Trial",)),
    ("Clinical trial", ("Clinical Trial",)),          # also "Clinical Trial, Phase III" etc.: a prefix match
    ("Observational study", ("Observational Study",)),
    ("Review", ("Review",)),
    ("Case report", ("Case Reports",)),
)


def study_type(pub_types: list[str] | None) -> str | None:
    """The label of an article, from the publication types PubMed gives it: the first of STUDY_TYPES that matches, or None.

    "Clinical trial" also matches longer names, such as "Clinical Trial, Phase III".
    """
    types = [str(p).strip() for p in pub_types or []]
    for label, names in STUDY_TYPES:
        for name in names:
            if any(p == name or (label == "Clinical trial" and p.startswith(name)) for p in types):
                return label
    return None


async def mesh_check(client: httpx.AsyncClient, terms: list[str] | None) -> list[str]:
    """The official MeSH headings for these terms, in the order asked, each once.

    MeSH is PubMed's list of medical subjects. A model likes to make headings up, so only a term that PubMed itself knows comes
    back. This never raises: without headings the search still works, only less precisely.
    """
    try:
        want = []
        seen = set()
        if terms:
            for t in terms:
                t = str(t).strip()
                if not t or len(t) > 80 or '"' in t:
                    continue
                if t.lower() in seen:
                    continue
                seen.add(t.lower())
                want.append(t)
                if len(want) >= 8:
                    break

        if not want:
            return []

        r = await ncbi_get(
            client, "/esearch.fcgi",
            params={
                "db": "mesh",
                "term": " OR ".join(f'"{t}"[MeSH Terms]' for t in want),
                "retmode": "json",
                "retmax": 20,
            },
            headers={"User-Agent": UA},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        ids = r.json()["esearchresult"].get("idlist")
        if not ids:
            return []

        r = await ncbi_get(
            client, "/esummary.fcgi",
            params={"db": "mesh", "id": ",".join(ids), "retmode": "json"},
            headers={"User-Agent": UA},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        res = r.json()["result"]
        records = [res[uid]["ds_meshterms"] for uid in res["uids"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return []

    out = []
    for t in want:
        for record in records:
            if any(t.lower() == term.lower() for term in record):
                heading = record[0]
                if heading not in out:
                    out.append(heading)
                break
    return out


def pubmed_term(query: str, filters: dict | None, mesh: list[str] | None = None) -> str:
    """The search term for PubMed: the words, the MeSH headings when there are any, and the filters.

    filters may have: types (keys of PUB_TYPES), years (a number), humans (true), languages (keys of LANGS). What we do not know
    is skipped.
    """
    if mesh:
        parts = ['((' + ' AND '.join(f'"{m}"[MeSH Terms]' for m in mesh) + ') OR (' + query.strip() + '))']
    else:
        parts = [f"({query.strip()})"]
    if filters:
        types = filters.get("types")
        if types:
            known = [PUB_TYPES[t] for t in types if t in PUB_TYPES]
            if known:
                parts.append("(" + " OR ".join(known) + ")")
        years = filters.get("years")
        if years and years > 0:
            parts.append(f'"last {years} years"[dp]')
        if filters.get("humans"):
            parts.append("humans[mh]")
        languages = filters.get("languages")
        if languages:
            known_langs = [LANGS[x] for x in languages if x in LANGS]
            if known_langs:
                parts.append("(" + " OR ".join(known_langs) + ")")
    return " AND ".join(parts)


async def pubmed_search(client: httpx.AsyncClient, query: str, filters: dict | None = None, n: int = 5,
                        mesh: list[str] | None = None, info: dict | None = None) -> list[dict]:
    """Articles from PubMed, the most relevant first: [{"pmid", "title", "journal", "year", "types", "type", "abstract", "url"}].

    info: a dict that gets how PubMed read the search ("term", "translation") and how many articles there are ("count").
    Raises ToolError when PubMed fails. Nothing found is an empty list.
    """
    term = pubmed_term(query, filters, mesh)
    try:
        r = await ncbi_get(
            client, "/esearch.fcgi",
            params={"db": "pubmed", "term": term, "retmode": "json",
                    "retmax": n, "sort": "relevance"},
            headers={"User-Agent": UA}, timeout=20)
    except httpx.HTTPError as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    if r.status_code != 200:
        raise ToolError(f"PubMed answered {r.status_code}")
    try:
        esr = r.json()["esearchresult"]
        ids = esr["idlist"]
    except (ValueError, KeyError) as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    if info is not None:
        try:
            count = int(esr.get("count") or len(ids))
        except (ValueError, TypeError):
            count = len(ids)
        info["term"] = term
        info["translation"] = str(esr.get("querytranslation") or "")
        info["count"] = count
    if not ids:
        return []
    try:
        r2 = await ncbi_get(
            client, "/efetch.fcgi",
            params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
            timeout=30)
    except httpx.HTTPError as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    if r2.status_code != 200:
        raise ToolError(f"PubMed answered {r2.status_code}")
    try:
        root = ET.fromstring(r2.content)
    except ET.ParseError as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    results: list[tuple[str, dict]] = []
    for article in root.iter("PubmedArticle"):
        try:
            pmid_el = article.findtext(".//PMID")
            if pmid_el is None:
                raise KeyError("PMID")
            article_title = article.find(".//ArticleTitle")
            raw = " ".join(title for title in article_title.itertext()) if article_title is not None else ""
            title = re.sub(r"\s+", " ", raw).strip()
            abstract_el = article.find(".//Abstract")
            abstract = ""
            if abstract_el is not None:
                abstract = " ".join(
                    t for t in (elem.text for elem in abstract_el.iter("AbstractText"))
                    if t
                )
            abstract = re.sub(r"\s+", " ", abstract).strip()
            abstract = abstract[:ABSTRACT_CHARS]
            pubdate = article.find(".//PubDate")
            year_el = pubdate.find("Year") if pubdate is not None else None
            medline_el = pubdate.find("MedlineDate") if pubdate is not None else None
            if year_el is not None and year_el.text:
                year = year_el.text
            elif medline_el is not None and medline_el.text:
                year = medline_el.text[:4]
            else:
                year = ""
            journal_el = article.find(".//Journal/Title")
            journal = journal_el.text if journal_el is not None and journal_el.text else ""
            all_types = []
            pt_el = article.find(".//PublicationTypeList")
            if pt_el is not None:
                for pt in pt_el.iter("PublicationType"):
                    if pt.text:
                        all_types.append(pt.text)
            url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid_el}/"
            results.append((pmid_el, {
                "pmid": pmid_el,
                "title": title,
                "journal": journal,
                "year": year,
                "types": all_types[:4],
                "type": study_type(all_types),
                "abstract": abstract,
                "url": url,
            }))
        except (KeyError, ValueError, AttributeError) as e:
            raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    order = {pid: i for i, pid in enumerate(ids)}
    results.sort(key=lambda x: order.get(x[0], 999999))
    return [r[1] for r in results]


_PMC = re.compile(r"^https?://(?:pmc\.ncbi\.nlm\.nih\.gov|(?:www\.)?ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)", re.I)


def pmc_id(url: str) -> str | None:
    """The PubMed Central id in a link ("PMC1234567"), or None when the link goes elsewhere."""
    m = _PMC.match(url or "")
    return m.group(1).upper() if m else None


async def pmc_text(client: httpx.AsyncClient, pmcid: str) -> dict:
    """An article from PubMed Central as a page: {"title", "url", "text", "full"}. Raises ToolError without a readable text."""
    digits = pmcid.upper().removeprefix("PMC")
    try:
        r = await ncbi_get(
            client, "/efetch.fcgi",
            params={"db": "pmc", "id": digits, "retmode": "xml"},
            headers={"User-Agent": UA},
            timeout=30,
        )
    except httpx.HTTPError as e:
        raise ToolError(f"PubMed Central failed ({type(e).__name__})") from e

    if r.status_code != 200:
        raise ToolError(f"PubMed Central answered {r.status_code}")

    try:
        root = ET.fromstring(r.text)
    except ET.ParseError:
        raise ToolError("PubMed Central failed (ParseError)")

    art = root.find(".//article")
    if art is None:
        raise ToolError(f"PubMed Central has no text for {pmcid}")

    # Extract title
    title_el = art.find(".//article-title")
    if title_el is not None:
        title = "".join(title_el.itertext()).strip()
        title = re.sub(r"\s+", " ", title)
    else:
        title = ""

    # Extract text from <abstract> and <body> <p> elements
    parts: list[str] = []
    for p in art.findall(".//abstract//p") + art.findall(".//body//p"):
        txt = "".join(p.itertext()).strip()
        txt = re.sub(r"\s+", " ", txt)
        if txt:
            parts.append(txt)

    if not parts:
        raise ToolError(f"PubMed Central has no text for {pmcid}")

    text = " ".join(parts)
    return {"title": title or pmcid, "url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid.upper()}/",
            "text": text[:PAGE_CHARS], "full": text[:FULL_CHARS]}
