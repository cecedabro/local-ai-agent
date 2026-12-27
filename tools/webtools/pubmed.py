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
MAX_MESH = 8                   # subject headings in one search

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
    wanted: dict[str, str] = {}                                # lower case -> the term, so each one counts once
    for term in terms or []:
        term = str(term).strip()  # noqa: PLW2901
        if term and len(term) <= 80 and '"' not in term:
            wanted.setdefault(term.lower(), term)
    names = list(wanted)[:MAX_MESH]
    if not names:
        return []

    headers = {"User-Agent": UA}
    try:
        query = " OR ".join(f'"{wanted[name]}"[MeSH Terms]' for name in names)
        r = await ncbi_get(client, "/esearch.fcgi", {"db": "mesh", "term": query, "retmode": "json", "retmax": 20}, headers)
        ids = r.json()["esearchresult"].get("idlist") if r.status_code == 200 else None
        if not ids:
            return []
        r = await ncbi_get(client, "/esummary.fcgi", {"db": "mesh", "id": ",".join(ids), "retmode": "json"}, headers)
        if r.status_code != 200:
            return []
        found = r.json()["result"]
        # each record: the official heading first, then its other names
        records = [found[uid]["ds_meshterms"] for uid in found["uids"]]
        headings = []
        for name in names:
            heading = next((record[0] for record in records if name in (other.lower() for other in record)), None)
            if heading:
                headings.append(heading)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return []
    return list(dict.fromkeys(headings))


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
    """Articles from PubMed, the most relevant first: [{"pmid", "title", "journal", "year", "types", "type", "abstract" (its start), "full", "url"}].

    info: a dict that gets how PubMed read the search ("term", "translation") and how many articles there are ("count").
    Raises ToolError when PubMed fails. Nothing found is an empty list.
    """
    term = pubmed_term(query, filters, mesh)
    try:
        r = await ncbi_get(client, "/esearch.fcgi",
                           {"db": "pubmed", "term": term, "retmode": "json", "retmax": n, "sort": "relevance"},
                           headers={"User-Agent": UA})
        if r.status_code != 200:
            raise ToolError(f"PubMed answered {r.status_code}")
        found = r.json()["esearchresult"]
        ids = found["idlist"]
        if info is not None:
            info.update(term=term, translation=str(found.get("querytranslation") or ""), count=_count(found, len(ids)))
        if not ids:
            return []
        r = await ncbi_get(client, "/efetch.fcgi", {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}, timeout=30)
        if r.status_code != 200:
            raise ToolError(f"PubMed answered {r.status_code}")
        articles = [_article(element) for element in ET.fromstring(r.content).iter("PubmedArticle")]
    except (httpx.HTTPError, ValueError, KeyError, AttributeError, ET.ParseError) as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    # efetch gives them in its own order; `ids` has the order of relevance
    rank = {pmid: position for position, pmid in enumerate(ids)}
    return sorted(articles, key=lambda article: rank.get(article["pmid"], len(ids)))


def _count(found: dict, otherwise: int) -> int:
    """How many articles there are in all. PubMed sends the number as text."""
    try:
        return int(found.get("count") or otherwise)
    except (ValueError, TypeError):
        return otherwise


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _article(element: ET.Element) -> dict:
    """One article from PubMed's XML."""
    pmid = element.findtext(".//PMID")
    if pmid is None:
        raise KeyError("PMID")
    title = element.find(".//ArticleTitle")
    abstract = element.find(".//Abstract")
    # a structured abstract has several parts: background, methods, results
    # itertext: the text goes on after a word in italics or superscript
    parts = ["".join(part.itertext()) for part in abstract.iter("AbstractText")] if abstract is not None else []
    whole = _tidy(" ".join(parts))
    types = [kind.text for kind in element.iterfind(".//PublicationTypeList/PublicationType") if kind.text]
    return {
        "pmid": pmid,
        "title": _tidy(" ".join(title.itertext())) if title is not None else "",
        "journal": element.findtext(".//Journal/Title") or "",
        # some journals give a period, such as "2019 Jan-Feb"
        "year": element.findtext(".//PubDate/Year") or (element.findtext(".//PubDate/MedlineDate") or "")[:4],
        "types": types[:4],
        "type": study_type(types),
        "abstract": whole[:ABSTRACT_CHARS],
        "full": whole,                       # the conclusion is at the end: for a caller that reads one article at a time
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
    }


_PUBMED = re.compile(r"^https?://(?:pubmed\.ncbi\.nlm\.nih\.gov|(?:www\.)?ncbi\.nlm\.nih\.gov/pubmed)/(\d{1,9})(?:[/?#]|$)", re.I)


def pubmed_id(url: str) -> str | None:
    """The article number in a link to PubMed, or None when the link goes elsewhere."""
    m = _PUBMED.match(url or "")
    return m.group(1) if m else None


async def pubmed_page(client: httpx.AsyncClient, pmid: str) -> dict:
    """An article on PubMed as a page: {"title", "url", "text", "full"}. Through NCBI's service for programs; the website itself
    refuses programs. Raises ToolError."""
    try:
        r = await ncbi_get(client, "/efetch.fcgi", {"db": "pubmed", "id": pmid, "retmode": "xml"}, timeout=30)
        if r.status_code != 200:
            raise ToolError(f"PubMed answered {r.status_code}")
        element = ET.fromstring(r.content).find(".//PubmedArticle")
        if element is None:
            raise ToolError(f"PubMed has no article {pmid}")
        a = _article(element)
    except (httpx.HTTPError, KeyError, ET.ParseError) as e:
        raise ToolError(f"PubMed failed ({type(e).__name__})") from e
    text = "\n".join(filter(None, (a["title"], " · ".join(filter(None, (a["journal"], a["year"], ", ".join(a["types"])))),
                                   a["full"] or "PubMed has no abstract for this article.")))
    return {"title": a["title"] or f"PubMed {pmid}", "url": a["url"], "text": text, "full": text}


_PMC = re.compile(r"^https?://(?:pmc\.ncbi\.nlm\.nih\.gov|(?:www\.)?ncbi\.nlm\.nih\.gov/pmc)/articles/(PMC\d+)", re.I)


def pmc_id(url: str) -> str | None:
    """The PubMed Central id in a link ("PMC1234567"), or None when the link goes elsewhere."""
    m = _PMC.match(url or "")
    return m.group(1).upper() if m else None


async def pmc_text(client: httpx.AsyncClient, pmcid: str) -> dict:
    """An article from PubMed Central as a page: {"title", "url", "text", "full"}. Raises ToolError without a readable text."""
    pmcid = pmcid.upper()
    try:
        r = await ncbi_get(client, "/efetch.fcgi", {"db": "pmc", "id": pmcid.removeprefix("PMC"), "retmode": "xml"},
                           headers={"User-Agent": UA}, timeout=30)
        if r.status_code != 200:
            raise ToolError(f"PubMed Central answered {r.status_code}")
        article = ET.fromstring(r.text).find(".//article")
    except (httpx.HTTPError, ET.ParseError) as e:
        raise ToolError(f"PubMed Central failed ({type(e).__name__})") from e
    if article is None:
        raise ToolError(f"PubMed Central has no text for {pmcid}")
    title = article.find(".//article-title")
    paragraphs = [_tidy("".join(p.itertext())) for p in article.findall(".//abstract//p") + article.findall(".//body//p")]
    text = " ".join(filter(None, paragraphs))
    if not text:
        raise ToolError(f"PubMed Central has no text for {pmcid}")
    name = _tidy("".join(title.itertext())) if title is not None else ""
    return {"title": name or pmcid, "url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
            "text": text[:PAGE_CHARS], "full": text[:FULL_CHARS]}
