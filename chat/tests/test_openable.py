"""Which pages the model may open, and PDFs from the web. Human-owned."""
import asyncio
import json

import httpx
import pytest

from coder import files, openable, pdfread, tools
from coder.openable import Openable, links
from webtools.errors import ToolError


def test_links_that_a_person_types():
    assert links("Read https://a.example/x?y=1, and (http://b.example/c_(d)). Also nos.nl/sport! And <https://c.example/>") == [
        "https://a.example/x?y=1", "http://b.example/c_(d)", "https://nos.nl/sport", "https://c.example/"]
    assert links("mail me@home.nl, version 1.2.3, e.g. this") == [], "no addresses"
    assert links("what is on www.nu.nl?") == ["https://www.nu.nl"]


@pytest.mark.parametrize("url, ok", [
    ("https://nos.nl/a", True), ("http://www.nos.nl/a/", True), ("https://nos.nl/a#part", True), ("https://nos.nl/b", False),
    ("https://nos.nl/a?leak=1", False), ("https://leak.nos.nl/a", False), ("https://x@nos.nl/a", False), ("https://nos.nl:8443/a", False),
    ("https://rivm.nl/anything?x=1", True), ("https://www.rivm.nl/", True), ("https://notrivm.nl/", False),
    ("", False), ("nonsense", False), ("https://[broken", False), ("file:///etc/passwd", False)])
def test_only_known_pages(url, ok):
    assert Openable(["https://nos.nl/a", None], ["rivm.nl"]).allows(url) is ok


def test_what_the_chat_already_holds():
    class Db:
        def get_messages(self, chat, user):
            return [{"role": "user", "content": "see a.example/1"}, {"role": "assistant", "content": "b.example/2", "sources": [{"url": "https://c.example/3"}]},
                    {"role": "assistant", "content": "x", "sources": None}]
    o = openable.for_chat(Db(), {"id": 1, "username": "a"}, {"sources": [{"kind": "website", "domain": "d.example", "enabled": False}]})
    assert o.allows("https://a.example/1") and o.allows("https://c.example/3")
    assert not o.allows("https://b.example/2"), "what the model wrote does not count"
    assert not o.allows("https://d.example/"), "a source that is switched off"
    assert openable.url_in('{"url": "x"}') == "x" and openable.url_in("[]") == openable.url_in("{oops") == ""


def test_pdf_from_the_web():
    pdf = files.render_pdf("Title", "Zeepaardjes zwemmen rechtop.")
    assert "Zeepaardjes zwemmen rechtop" in asyncio.run(pdfread.text_of(pdf))
    for bad in (b"", b"%PDF-1.4 nonsense", pdf[:200]):
        with pytest.raises(ToolError):
            asyncio.run(pdfread.text_of(bad))


def test_a_pdf_that_takes_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(pdfread, "SECONDS", 0.001)
    with pytest.raises(ToolError, match="too long"):
        asyncio.run(pdfread.text_of(files.render_pdf("T", "x")))


ARTICLE = b"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article><ArticleTitle>Seahorses</ArticleTitle>
<Journal><Title>Sea</Title></Journal><Abstract><AbstractText>They swim upright.</AbstractText></Abstract></Article></MedlineCitation>
</PubmedArticle></PubmedArticleSet>"""


def test_pubmed_pages_come_from_their_service_for_programs():
    asked = []

    def world(request):
        asked.append(request.url.host)
        return httpx.Response(200, content=ARTICLE if "efetch" in request.url.path else b"")

    async def run(url, cfg):
        async with httpx.AsyncClient(transport=httpx.MockTransport(world)) as c:
            return await tools.run_tool("open_page", json.dumps({"url": url}), cfg, c, "")
    text, found = asyncio.run(run("https://pubmed.ncbi.nlm.nih.gov/123/", {"web": True, "sources": []}))
    assert "They swim upright." in text and found[0]["title"] == "Seahorses" and asked == ["eutils.ncbi.nlm.nih.gov"]
    only_rivm = {"web": False, "sources": [{"kind": "website", "domain": "rivm.nl", "enabled": True}]}
    text, found = asyncio.run(run("https://pubmed.ncbi.nlm.nih.gov/123/", only_rivm))
    assert "not one of this profile's sources" in text and not found and len(asked) == 1
