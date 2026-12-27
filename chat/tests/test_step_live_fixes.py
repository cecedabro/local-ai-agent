"""Fixes after the first live week (2026-11-20): keep-alive pings, answer language, web search off for Clear Source,
login failure window, the visitor's address. Run: make chat-test K=live_fixes
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from coder import app as appmod, db as dbm, profiles, research


def test_live_pings_while_quiet(monkeypatch):
    monkeypatch.setattr(appmod, "LIVE_PING", 0.01)

    async def go():
        live = appmod.Live("u1")
        got = []

        async def reader():
            async for c in live.follow():
                got.append(c)
        t = asyncio.create_task(reader())
        await asyncio.sleep(0.05)
        live.add("a")
        live.finish()
        await asyncio.wait_for(t, 1)
        return got
    got = asyncio.run(go())
    assert got[0] == ": ping\n\n" and got[-1] == "a", "a comment line keeps the connection open, then the events"


def test_answer_language():
    assert research.answer_language("Werkt apixaban?").startswith("Dutch")
    assert research.answer_language("Wat is de eerste keus bij een blaasontsteking?").startswith("Dutch")
    assert research.answer_language("what are the effects of paracetamol on stomach health") == "English"
    assert research.answer_language("Is it safe?") == "English"
    m = research.evidence_messages("what are the effects of paracetamol on stomach health", [], {"instructions": ""})
    assert "in English" in m[0]["content"] and "only once" in m[0]["content"]


def test_clear_source_starts_without_web(tmp_path):
    d = dbm.DB(str(tmp_path))
    d.init_schema()
    d.create_user("u1", "x", [])
    assert profiles.config(d, "u1", "evidence")["web"] is False
    assert profiles.config(d, "u1", "evidence")["web"] is False, "stays off"
    assert profiles.config(d, "u1", "general")["web"] is True


def test_login_failures_expire(tmp_path):
    d = dbm.DB(str(tmp_path))
    d.init_schema()
    conn = d._connect()
    for i in range(5):
        conn.execute("INSERT INTO login_failures (key, at) VALUES (?, ?)", ("user:x", f"2000-01-01T00:00:0{i}+00:00"))
    conn.commit()
    assert not d.has_recent_failures("user:x"), "old failures don't count"
    for _ in range(5):
        d.record_login_failure("user:y")
    # record_login_failure may collapse same-instant rows; count what is stored
    n = conn.execute("SELECT COUNT(*) FROM login_failures WHERE key='user:y'").fetchone()[0]
    assert d.has_recent_failures("user:y", limit=n)


def test_client_ip():
    req = SimpleNamespace(headers={"cf-connecting-ip": "203.0.113.9"}, client=SimpleNamespace(host="10.0.0.1"))
    assert appmod.client_ip(req) == "203.0.113.9"
    req = SimpleNamespace(headers={"x-forwarded-for": "1.2.3.4"}, client=SimpleNamespace(host="10.0.0.1"))
    assert appmod.client_ip(req) == "10.0.0.1", "X-Forwarded-For is ignored"


def test_static_files_are_revalidated(tmp_path):
    from fastapi.testclient import TestClient
    c = TestClient(appmod.create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "a", "ADMIN_PASSWORD": "pw-long-enough-1"}))
    r = c.get("/static/css/chat.css")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", "a deploy reaches the browser at once"


def test_scripts_and_styles_have_an_address_of_their_own_per_release(tmp_path):
    """Cloudflare lets browsers keep scripts for 4 hours, whatever the header above says: a new script then ran with an old module (2026-12-26)."""
    from fastapi.testclient import TestClient
    app = appmod.create_app({"DATA_DIR": str(tmp_path), "ADMIN_USER": "a", "ADMIN_PASSWORD": "pw-long-enough-1", "DEVICE_GATE": "1"})
    with TestClient(app) as c:
        _check_addresses(c)


def _check_addresses(c):
    import re
    from pathlib import Path
    from coder import assets
    page = c.get("/login").text                                                          # the gate's page, for a device it doesn't know
    links = re.findall(r'(?:src|href)="([^"]*/static/[^"]*)"', page)
    assert links and all(u.startswith(assets.V + "/static/") for u in links), links
    r = c.get(f"{assets.V}/static/js/lock.js")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"] and r.content == (assets.STATIC / "js" / "lock.js").read_bytes()
    assert c.get("/v-000000000000/static/js/lock.js").headers["cache-control"] == "no-store", "a page of another release: right for now, never kept"
    assert c.get(f"{assets.V}/static/js/none.js").headers["cache-control"] == "no-store"
    assert c.get(f"{assets.V}/static/../coder/app.py").status_code == 404 and c.get(f"{assets.V}/api/me").status_code == 404
    here = Path(assets.__file__).parent / "templates"
    for t in here.glob("*.html"):
        assert not re.search(r'"/static/[^"]*\.(js|css)"', t.read_text()), f"{t.name}: write {{{{ v }}}} before /static/"
    for f in (assets.STATIC / "js").glob("*.js"):
        assert not re.search(r'(from|import\()\s*"/static/', f.read_text()), f"{f.name}: import with ./"


# ---------------------------------------------------------------- a profile seeded with an older list gets the new one once
def test_old_clear_source_profile_gets_the_dutch_list_once(tmp_path):
    d = dbm.DB(str(tmp_path))
    d.init_schema()
    d.create_user("lisa", "x", [])
    d.add_source("lisa", "evidence", "pubmed", "PubMed", note="")
    d.add_source("lisa", "evidence", "website", "rivm.nl", domain="rivm.nl", note="")
    d.set_profile_settings("lisa", "evidence", seeded=True, web=True)        # what an older version left behind
    cfg = profiles.config(d, "lisa", "evidence")
    seed_domains = {c.get("domain") for c in profiles.SEED["evidence"] if c["kind"] == "website"}
    have = {s["domain"] for s in cfg["sources"] if s["kind"] == "website"}
    assert seed_domains <= have, "the Dutch defaults were added"
    assert sum(s["kind"] == "pubmed" for s in cfg["sources"]) == 1, "PubMed not doubled"
    assert cfg["web"] is False and d.get_profile_settings("lisa", "evidence")["seeded"] is True
    gone = next(s for s in cfg["sources"] if s["kind"] == "website" and s["domain"] != "rivm.nl")
    d.delete_source(gone["id"], "lisa")
    d.set_profile_settings("lisa", "evidence", instructions="Kort.")         # saving settings keeps the list version
    again = profiles.config(d, "lisa", "evidence")
    assert gone["domain"] not in {s["domain"] for s in again["sources"]}, "a removed default stays removed"


# ---------------------------------------------------------------- the GPU lent out to the cv-skills demo
def test_busy_carries_the_gpu_taken_message():
    from coder import gateway

    class Resp:
        def __init__(self, body: bytes) -> None:
            self.body = body

        async def aread(self) -> bytes:
            return self.body

    taken = b'{"error": {"message": "The GPU is busy with the cv-skills demo; try again in a few minutes.", "type": "gpu_taken"}}'
    assert "cv-skills" in asyncio.run(gateway.busy_from(Resp(taken))).message
    assert asyncio.run(gateway.busy_from(Resp(b'{"error":"busy"}'))).message == ""
    assert asyncio.run(gateway.busy_from(Resp(b"not json"))).message == ""


def test_answer_stops_waiting_when_the_gpu_is_lent_out(tmp_path):
    import json

    from coder import answer, gateway
    from coder.db import DB
    d = DB(str(tmp_path))
    d.init_schema()
    d.create_user("u1", "x", ["chat"])
    c = d.create_chat("u1", "general")
    d.add_message(c["id"], "user", "hi")
    chat = d.get_chat(c["id"], "u1")
    calls = {"n": 0}

    async def stream(settings, messages, think, tools=None):
        calls["n"] += 1
        raise gateway.Busy("The GPU is busy with the cv-skills demo; try again in a few minutes.")
        yield  # pragma: no cover

    async def no_sleep(_):
        return None

    settings = SimpleNamespace(STATUS_URL="", CTX_DEFAULT=32768, WAIT_LIMIT=60)

    async def go():
        return [x async for x in answer.run_answer(d, settings, chat, True, stream=stream, sleep=no_sleep)]
    out = asyncio.run(go())
    errors = [json.loads(x.split("data: ", 1)[1]) for x in out if x.startswith("event: error")]
    assert errors and "cv-skills" in errors[0]["error"] and errors[0]["status"] == 503
    assert calls["n"] == 1                                    # no waiting loop
    d.close()


# ---------------------------------------------------------------- Clear Source quality (UX review CS-1 … CS-8)
from coder import verify  # noqa: E402

SRC = ("Bij een ongecompliceerde cystitis is nitrofurantoïne de eerste keus. Geef 2 dd 100 mg MR gedurende 5 dagen. "
       "If the risk is low (<3 points), antibiotics are not indicated. Heterogeneity was high (I²=78%) across trials.")


def test_fix_quote_keeps_the_promise():
    assert verify.fix_quote("Geef 2 dd 100 mg MR gedurende 5 dagen.", SRC) == ("Geef 2 dd 100 mg MR gedurende 5 dagen.", "exact")
    assert verify.fix_quote("antibiotics are not indi", SRC) == ("If the risk is low (<3 points), antibiotics are not indicated.", "extended")
    assert verify.fix_quote("Heterogeneity was high (I=78%) across trials", SRC) == \
        ("Heterogeneity was high (I²=78%) across trials.", "aligned")
    assert verify.fix_quote("Paracetamol is the first choice for fever in children", SRC) == (None, "")
    for q in ("antibiotics are not indicated.", "Heterogeneity was high (I²=78%) across trials"):
        assert verify.find_quote(q, SRC)
    assert verify.find_quote("Niet vanaf 27 weken zwanger", "Niet vanaf 27 weken zwanger\\n\\nDeze pijnstillers")


def test_is_title():
    t = "Vitamin D and bone health in adults: a systematic review"
    assert verify.is_title(t + ". (Systematic review · BMJ · 2023)", t)
    assert not verify.is_title(t + " showed fewer fractures in women over 70", t)


def test_tidy_headings_and_quotes():
    sources = [{"n": 1, "title": "NHG", "text": SRC}]
    text = ('## Short answer: two or three sentences.\n\nNitrofurantoïne [1].\n\n'
            '> "antibiotics are not indi" [1]\n\nUitleg [1].\n\n> "Made up words that are nowhere at all" [1]\n\nEinde [1].')
    out, removed = research.tidy(text, sources)
    assert out.startswith("## Short answer\n") and '> "If the risk is low (<3 points), antibiotics are not indicated." [1]' in out
    assert "Made up" not in out and removed == 1 and "\n\n\n" not in out


def test_read_one_statuses():
    src = {"n": 1, "title": "Cystitis", "url": "u", "text": SRC}

    def run_with(*replies):
        it = iter(replies)

        async def complete(settings, messages):
            return next(it)
        return asyncio.run(research.read_one("Q", src, SimpleNamespace(), complete))
    q, st = run_with('{"quotes": ["Heterogeneity was high (I=78%) across trials"]}')
    assert q == ["Heterogeneity was high (I²=78%) across trials."] and st["status"] == "used" and st["fixed"] == 1
    assert run_with('{"quotes": []}')[1]["status"] == "not relevant"
    assert run_with('{"quotes": ["Totally different words that are not there"]}')[1]["status"] == "unchecked"
    assert run_with("Sorry, I cannot.", "still not json")[1]["status"] == "unreadable"
    assert run_with("Sorry.", '{"quotes": ["Geef 2 dd 100 mg MR gedurende 5 dagen."]}')[1]["status"] == "used"


def test_on_topic_only_checks_broad_hits():
    item = {"query": "cystitis nitrofurantoin women"}
    junk = {"kind": "pubmed", "title": "Vibrio cholerae in coastal water", "text": "Cholera outbreaks.", "broad": True}
    assert not research.on_topic(junk, item)
    assert research.on_topic({**junk, "broad": False}, item), "a filtered PubMed search chose it: it is read"
    assert research.on_topic({**junk, "title": "Nitrofurantoin for cystitis"}, item)


def test_plan_gets_the_notes_and_file_questions():
    cfg = {"sources": [{"kind": "website", "domain": "richtlijnen.nhg.org", "title": "NHG", "enabled": True,
                        "note": "Gebruik dit eerst bij de eerste lijn"}], "web": False}
    m = research.plan_messages("Q", cfg)[0]["content"]
    assert "site:richtlijnen.nhg.org (NHG): Gebruik dit eerst bij de eerste lijn" in m and "{notes}" not in m
    assert research.about_the_file("Summarise this file in one sentence.")
    assert research.about_the_file("Vat dit document samen")
    assert not research.about_the_file("Mag ik ibuprofen in de zwangerschap?")


def test_rank_patient_info_after_studies():
    page = lambda site: {"kind": "page", "site": site}                        # noqa: E731
    assert research.rank(page("richtlijnen.nhg.org")) < research.rank(page("farmacotherapeutischkompas.nl")) \
        < research.rank({"kind": "pubmed", "type": "RCT"}) < research.rank(page("thuisarts.nl")) < research.rank(page(None))


def test_a_website_the_user_named_and_grouped():
    src = {"kind": "website", "domain": "nhg.example", "title": "NHG", "filters": {"group": "guidelines"}}
    assert profiles.group_of(src) == "guidelines" and profiles.label_of(src) == "NHG"
    assert profiles.group_of({**src, "filters": {"group": "bogus"}}) == "websites"
    assert profiles.label_of({"kind": "website", "domain": "lareb.nl", "title": "lareb.nl"}) == "Lareb"


# ---------------------------------------------------------------- the real-model test of 2026-12-27
def test_a_quote_is_a_whole_sentence():
    text = ("Melatonin helped a little. However, melatonin had no significant effect on sleep latency, wake during the sleep\nand "
            "early waking (p<0.05). More work is needed.\nDosering\nVolwassenen 400 mg\nKinderen 200 mg\n\nEinde")
    whole = "However, melatonin had no significant effect on sleep latency, wake during the sleep and early waking (p<0.05)."
    for q in ("However, melatonin had no significant effect on sleep latency, wake during the sleep",
              "melatonin had no significant effect on sleep latency", "wake during the sleep and early waking (p<0.05)."):
        assert verify.fix_quote(q, text) == (whole, "extended")
        assert verify.find_quote(whole, text)
    assert verify.fix_quote("Melatonin helped a little.", text)[1] == "exact"
    assert verify.fix_quote("Volwassenen 400 mg", text) == ("Volwassenen 400 mg", "exact"), "a line of a list ends at its line"
    endless = "word " * 100 + "in the middle of it " + "word " * 100
    assert verify.fix_quote("in the middle of it", endless) == ("in the middle of it", "exact"), "no end in reach: as it is"


def test_the_warning_that_sources_differ():
    out, _ = research.tidy("## Short answer\nMixed. ⚠ Bronnen verschillen: A says x [1], B says y [2].\n\nMore.", [], "English")
    assert out == "## Short answer\nMixed.\n\n⚠ Sources differ: A says x [1], B says y [2].\n\nMore."
    out, _ = research.tidy("**⚠ Sources differ:** A [1].", [], "Dutch (Nederlands)")
    assert out == "⚠ Bronnen verschillen: A [1]."
    good = "Kort.\n\n⚠ Bronnen verschillen: A [1]."
    assert research.tidy(good, [], "Dutch (Nederlands)")[0] == good


def test_a_journal_is_no_guideline():
    assert research.is_publication("2024 - NVOG", "https://www.nvog.nl/wp-content/uploads/2025/03/NTOG_2024_6_web.pdf")
    assert research.is_publication("Minutes of the PRAC meeting on 05-08 February 2024", "https://www.ema.europa.eu/x.pdf")
    assert not research.is_publication("Pijnbehandeling tijdens de bevalling", "https://www.nvog.nl/wp-content/uploads/pijn.pdf")
    assert not research.is_publication("Rest 30 minutes after a vaccination", "https://www.rivm.nl/rust")
    src = {"n": 1, "kind": "page", "site": "nvog.nl", "type": research.PUBLICATION}
    assert "NOT a guideline" in research.source_kind(src)
    assert research.rank({**src, "type": None}) < research.rank({"kind": "pubmed", "type": "RCT"}) < research.rank(src)


def test_a_long_pdf_gives_the_part_that_fits():
    from coder import files
    text = "Voorwoord van dit verslag.\n\n" + "\n\n".join(
        f"Onderwerp {i}. " + "Dit gaat over iets heel anders en staat er alleen om het lang te maken. " * 12 for i in range(60))
    text += "\n\nIbuprofen is gecontra-indiceerd in het derde trimester van de zwangerschap."
    got = asyncio.run(research.pdf_reader("ibuprofen zwangerschap trimester")(files.render_pdf("Verslag", text)))
    assert len(got) <= research.SOURCE_CHARS and "gecontra-indiceerd" in " ".join(got.split())


def test_words_split_at_the_end_of_a_line():
    assert research.join_wrapped("tijdens de zwanger-\nschap") == "tijdens de zwangerschap"
    assert research.join_wrapped("a long-term effect, long-\nterm use") == "a long-term effect, long-term use"


def test_a_search_summary_only_for_a_site_that_refuses():
    from coder import tools

    class T:
        error = ""
        pmc_id = staticmethod(lambda url: None)

        async def web_search(self, client, searxng_url, q, site=None):
            return [{"title": "R", "url": "https://nvog.nl/a", "snippet": "Een samenvatting van de zoekmachine. " * 4}]

        async def fetch_page(self, client, url, resolve=None, allowed=None, read_pdf=None):
            assert read_pdf is not None, "Clear Source reads PDFs"
            raise tools.ToolError(self.error)
    for error, n in (("the page answered 401", 1), ("blocked by a bot check", 1), ("this PDF could not be read", 0)):
        t = T()
        t.error = error
        got, _ = asyncio.run(research.gather([{"source": "site:nvog.nl", "query": "q"}], {"sources": []}, None, "", t))
        assert len(got) == n, error


def test_a_heading_has_its_name_once():
    text = "## Short answer (in Dutch: Kort antwoord)\nA [1].\n\n## Studies (Onderzoek)\n## Studies (n = 3)"
    assert research.tidy(text, [], "English")[0] == "## Short answer\nA [1].\n\n## Studies\n## Studies (n = 3)"
    assert research.tidy(text, [], "Dutch (Nederlands)")[0].startswith("## Kort antwoord\nA [1].\n\n## Onderzoek\n")


def test_the_whole_abstract_is_the_source():
    class T:
        async def pubmed_search(self, client, q, filters=None, n=5, mesh=None, info=None):
            return [{"title": f"S{i}", "url": f"u{i}", "journal": "J", "year": "2020", "type": "RCT", "abstract": "Start",
                     "full": "Start and the conclusion."} for i in range(3)]
    cfg = {"sources": [{"kind": "pubmed", "enabled": True, "filters": {}}]}
    got, _ = asyncio.run(research.gather([{"source": "pubmed", "query": "q"}], cfg, None, "", T()))
    assert [s["text"] for s in got] == ["Start and the conclusion."] * 3


def test_a_number_behind_the_full_stop_counts():
    src = [{"n": 1, "title": "T", "text": SRC}, {"n": 2, "title": "U", "text": SRC}]
    out, _ = research.tidy("## Studies\nMelatonin helps adults a little. [1] It is not advised for them. [1][2]\n\n```\na. [1]\n```", src)
    assert out == "## Studies\nMelatonin helps adults a little [1]. It is not advised for them [1][2].\n\n```\na. [1]\n```"
    assert not verify.check(out, src)["uncited"]
