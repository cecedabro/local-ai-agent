"""The shared tools against pretend servers. PubMed and most of the page reading are tested in chat/tests too, through Dewdrop."""
import asyncio

import httpx
import pytest

from webtools.errors import ToolError
from webtools import pages
from webtools.pages import fetch_page, fetch_picture, html_text, is_public, looks_blocked
from webtools.pubmed import pmc_id, pubmed_id, pubmed_term, study_type
from webtools.search import picture_search, web_search, within


def address(*ips):
    """A name server that always gives these addresses."""
    return lambda *_: [(0, 0, 0, "", (ip, 0)) for ip in ips]


def ask(world, function, *args, **kwargs):
    """Calls an async tool with a client that talks to `world` and not to the internet."""
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(world)) as client:
            return await function(client, *args, **kwargs)
    return asyncio.run(run())


def page(text="<title> A  title </title><p>Hello</p>", content_type="text/html", **more):
    return lambda request: httpx.Response(200, content=text.encode(), headers={"content-type": content_type}, **more)


@pytest.mark.parametrize("ip, public", [
    ("8.8.8.8", True), ("10.43.0.1", False), ("192.168.1.1", False), ("127.0.0.1", False), ("100.100.1.1", False),
    ("169.254.169.254", False), ("::1", False), ("fd00::1", False), ("fe80::1%eth0", False)])
def test_only_addresses_on_the_internet_are_public(ip, public):
    assert is_public("x", address(ip)) is public
    assert not is_public("x", address("8.8.8.8", "10.0.0.1")), "one private address is enough to refuse"
    assert not is_public("x", address()), "a name without an address"


def test_text_of_a_page():
    html = "<title>T</title><script>evil()</script><nav>menu</nav><h1>Head</h1><p>One  two</p><footer>end</footer>"
    assert html_text(html) == ("T", "Head\n\nOne two")
    assert looks_blocked("Just a moment...", "") and looks_blocked("", "Verify you are human")
    assert not looks_blocked("", "About captchas. recaptcha " * 100)


def test_read_a_page():
    got = ask(page(), fetch_page, "https://a.example/x", address("8.8.8.8"))
    assert got == {"title": "A title", "url": "https://a.example/x", "text": "Hello", "full": "Hello"}


@pytest.mark.parametrize("url", ["ftp://a.example/", "https://a.example:8443/", "https://a.example:port/", "https:///x", "file:///etc/passwd"])
def test_strange_addresses_are_refused(url):
    with pytest.raises(ToolError):
        ask(page(), fetch_page, url, address("8.8.8.8"))


def test_every_redirect_is_checked():
    asked = []

    def world(request):
        asked.append(request.url.host)
        return httpx.Response(302, headers={"location": "http://inside.example/secret"})
    names = lambda host, _: address("192.168.1.10" if host == "inside.example" else "8.8.8.8")()  # noqa: E731
    with pytest.raises(ToolError, match="not a public address"):
        ask(world, fetch_page, "https://a.example/", names)
    with pytest.raises(ToolError, match="only public https"):
        ask(world, fetch_page, "https://a.example/", address("8.8.8.8"), https_only=True)
    assert set(asked) == {"a.example"}, "it never went to the second address"
    with pytest.raises(ToolError, match="too many redirects"):
        ask(lambda r: httpx.Response(302, headers={"location": "/again"}), fetch_page, "https://a.example/", address("8.8.8.8"))


def test_what_is_not_a_readable_page():
    for world in (page(content_type="application/pdf"), page("<title>Just a moment...</title>"), lambda r: httpx.Response(404)):
        with pytest.raises(ToolError):
            ask(world, fetch_page, "https://a.example/", address("8.8.8.8"))
    with pytest.raises(ToolError, match="not one of"):
        ask(page(), fetch_page, "https://a.example/", address("8.8.8.8"), allowed=lambda host: host == "b.example")


def test_search():
    results = [{"url": "http://plain.example/", "title": "", "content": None}, {"url": "ftp://x"}, {"url": "https://www.rivm.nl/a", "title": "A"}]
    world = lambda request: httpx.Response(200, json={"results": results})  # noqa: E731
    assert [r["url"] for r in ask(world, web_search, "http://searx", "q")] == ["http://plain.example/", "https://www.rivm.nl/a"]
    assert [r["url"] for r in ask(world, web_search, "http://searx", "q", https_only=True)] == ["https://www.rivm.nl/a"]
    assert [r["title"] for r in ask(world, web_search, "http://searx", "q", site="rivm.nl")] == ["A"]
    for broken in (lambda r: httpx.Response(500), lambda r: httpx.Response(200, text="not json")):
        with pytest.raises(ToolError):
            ask(broken, web_search, "http://searx", "q")
    with pytest.raises(ToolError, match="not set up"):
        ask(world, web_search, "", "q")
    assert within("www.rivm.nl", "rivm.nl") and not within("notrivm.nl", "rivm.nl")


def test_pubmed_words():
    assert pubmed_term("x", {"years": 5, "humans": True, "types": ["rct", "unknown"]}) == \
        '(x) AND (randomized controlled trial[pt]) AND "last 5 years"[dp] AND humans[mh]'
    assert study_type(["Review", "Clinical Trial, Phase III"]) == "Clinical trial" and study_type(None) is None
    assert pmc_id("https://pmc.ncbi.nlm.nih.gov/articles/pmc12/") == "PMC12" and pmc_id("https://example.org") is None


def test_feeds_and_data_are_readable():
    got = ask(page("<rss><channel><title>News</title><item><description>Hello</description></item></channel></rss>", "application/rss+xml"),
              fetch_page, "https://a.example/", address("8.8.8.8"))
    assert got["title"] == "News" and "Hello" in got["text"]
    assert ask(page('{"a": 1}', "application/json"), fetch_page, "https://a.example/", address("8.8.8.8"))["text"] == '{"a": 1}'


def test_a_page_without_text_says_why():
    scripts = "<title>App</title><script>" + "x" * 6000 + "</script><p>Loading</p>"
    with pytest.raises(ToolError, match="only in a browser"):
        ask(page(scripts), fetch_page, "https://a.example/", address("8.8.8.8"))

    def cookies(request):
        if request.url.host == "news.example":
            return httpx.Response(302, headers={"location": "https://myprivacy.group.example/consent?back=x"})
        return httpx.Response(200, text="<p>We value your privacy</p>", headers={"content-type": "text/html"})
    with pytest.raises(ToolError, match="cookies"):
        ask(cookies, fetch_page, "https://news.example/", address("8.8.8.8"))


def test_pdf_only_with_a_reader(monkeypatch):
    async def reader(data):
        return " text of " + data.decode()
    world = page("a pdf", "application/pdf")
    got = ask(world, fetch_page, "https://a.example/my%20report.pdf", address("8.8.8.8"), read_pdf=reader)
    assert (got["title"], got["text"]) == ("my report.pdf", "text of a pdf")
    with pytest.raises(ToolError, match="cannot read application/pdf"):
        ask(world, fetch_page, "https://a.example/x.pdf", address("8.8.8.8"))
    monkeypatch.setattr("webtools.pages.MAX_PDF_BYTES", 3)
    with pytest.raises(ToolError, match="too large"):
        ask(world, fetch_page, "https://a.example/x.pdf", address("8.8.8.8"), read_pdf=reader)


def test_pubmed_links():
    assert pubmed_id("https://pubmed.ncbi.nlm.nih.gov/32887691/") == pubmed_id("http://www.ncbi.nlm.nih.gov/pubmed/32887691?x=1") == "32887691"
    assert pubmed_id("https://pubmed.ncbi.nlm.nih.gov/?term=x") is None and pubmed_id("https://evil.example/pubmed/1") is None


def test_a_pubmed_abstract_is_whole():
    import xml.etree.ElementTree as ET

    from webtools.pubmed import ABSTRACT_CHARS, _article
    xml = ("<PubmedArticle><PMID>1</PMID><ArticleTitle>T</ArticleTitle><Abstract><AbstractText>Heterogeneity (I<sup>2</sup>) was low. "
           + "Word. " * 400 + "</AbstractText><AbstractText><i>H. pylori</i> was the conclusion.</AbstractText></Abstract></PubmedArticle>")
    a = _article(ET.fromstring(xml))
    assert a["full"].startswith("Heterogeneity (I2) was low.") and a["full"].endswith("H. pylori was the conclusion.")
    assert len(a["abstract"]) == ABSTRACT_CHARS


def test_picture_search():
    asked = []
    results = [{"url": "https://cars.example/1", "title": "Red  car", "img_src": "https://cars.example/1.jpg", "thumbnail_src": "//small.example/1.jpg"},
               {"url": "https://cars.example/2", "img_src": "https://cars.example/1.jpg"}, {"url": "https://x.example/", "img_src": "data:image/png;base64,xx"}, "nonsense",
               {"url": "javascript:x", "img_src": "https://a.example/a.jpg"}, {"url": "https://b.example/", "title": "", "img_src": "", "thumbnail_src": "https://b.example/s.jpg"}]

    def world(request):
        asked.append(dict(request.url.params))
        return httpx.Response(200, json={"results": results})
    got = ask(world, picture_search, "http://searx", "red cars")
    assert got == [{"title": "Red car", "url": "https://cars.example/1", "picture": "https://cars.example/1.jpg", "small": "https://small.example/1.jpg"},
                   {"title": "b.example", "url": "https://b.example/", "picture": "https://b.example/s.jpg", "small": ""}]
    assert asked == [{"q": "red cars", "categories": "images", "safesearch": "2", "format": "json"}]


def test_fetch_a_picture():
    assert ask(page("PIXELS", "image/jpeg"), fetch_picture, "https://a.example/x.jpg", address("8.8.8.8")) == b"PIXELS"
    for world in (page(), lambda r: httpx.Response(404, headers={"content-type": "image/png"}), page("x" * (pages.MAX_PICTURE_BYTES + 1), "image/png"),
                  lambda r: httpx.Response(302, headers={"location": "ftp://a.example/x"})):
        with pytest.raises(ToolError):
            ask(world, fetch_picture, "https://a.example/x.jpg", address("8.8.8.8"))
    with pytest.raises(ToolError, match="not a public address"):
        ask(page("PIXELS", "image/jpeg"), fetch_picture, "https://nas.example/x.jpg", address("192.168.1.10"))
    inside = lambda host, _: address("10.0.0.1" if host == "in.example" else "8.8.8.8")()  # noqa: E731
    with pytest.raises(ToolError, match="not a public address"):
        ask(lambda r: httpx.Response(302, headers={"location": "https://in.example/x.jpg"}), fetch_picture, "https://a.example/x.jpg", inside)
