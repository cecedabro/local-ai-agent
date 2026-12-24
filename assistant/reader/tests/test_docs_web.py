import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import build_docs
from reader.app import Call, build_web, create_app, run
from reader.docs import Docs
from reader.files import Files
from reader.registry import ToolError
from reader.repos import Repos
from reader.web import Web, is_public, passage


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    d = tmp_path_factory.mktemp("docs")
    for name, text in {
        "k8s/tasks/drain.md": "---\ntitle: Safely Drain a Node\n---\n{{< note >}}Hi{{< /note >}} Some words about nodes and more.\n\n## Use kubectl drain\n\n"
                              "You can use `kubectl drain <node>` to evict all {{< glossary_tooltip text=\"Pods\" term_id=\"pod\" >}} from a node.\n",
        "k8s/contribute/x.md": "# Contribute\n\nkubectl drain is not a topic of this page about contributing.",
        "k3s/upgrades/index.mdx": "---\ntitle: Upgrades\n---\nimport X from 'x';\n\nUpgrade the server nodes one at a time, and drain them first.",
        "tldr/linux/df.md": "# df\n\n> Show free disk space.\n\n- Human-readable:\n\n`df {{[-h|--human-readable]}} {{path/to/dir}}`\n",
        "man/coreutils/df.1.txt": "DF(1)\n\nNAME\n       df - report file system space usage of the disk\n\nDESCRIPTION\n       df displays the amount of space available on the file system.\n",
    }.items():
        f = d / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    with pytest.raises(AssertionError, match="missing"):        # so small a set must not pass as the real thing
        build_docs.main(str(d / "docs.db"), str(d / "k8s"), str(d / "k3s"), str(d / "tldr"), str(d / "man"))
    return Docs(str(d / "docs.db"))


def test_docs(docs):
    got = docs.search_docs("how do I drain a node").sources
    assert got[0]["title"] == "Kubernetes: Safely Drain a Node, Use kubectl drain" and got[0]["url"] == "https://kubernetes.io/docs/tasks/drain/"
    assert "evict all Pods from" in got[0]["text"] and "{{" not in str(got) and not any("contribute" in s["url"] for s in got)
    assert docs.search_docs("drain nodes", "k3s").sources[0]["url"] == "https://docs.k3s.io/upgrades"
    assert "df --human-readable <path/to/dir>" in str(docs.search_docs("free disk space", "linux").sources)
    assert any("manpages.debian.org/bookworm/coreutils/df.1" in s["url"] for s in docs.search_docs("file system space", "linux").sources)
    assert "nothing" in docs.search_docs("zebra").text
    for odd in ('" OR part:x', "a' ; DROP", "NEAR(", "***"):
        try:
            docs.search_docs(odd)
        except Exception as e:  # noqa: BLE001
            assert type(e).__name__ == "ToolError"


PAGE = "<html><title>T</title><script>evil()</script><nav>menu</nav><p>Intro</p>" + "<p>filler text</p>" * 300 + "<p>The fix is to raise the cache limit.</p></html>"
asked = []


def world(request):
    asked.append(str(request.url))
    if request.url.host == "searx":
        return httpx.Response(200, json={"results": [{"url": u, "title": f"T{n}", "content": "snippet"} for n, u in enumerate(
            ["https://a.example/1", "https://b.example/home", "https://c.example/pdf", "http://plain.example/", "https://d.example/4"])]})
    if request.url.host == "b.example":
        return httpx.Response(302, headers={"location": "https://inside.example/secret"})
    if request.url.host == "c.example":
        return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    return httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})


def names(host, _):
    return [(0, 0, 0, "", ("192.168.1.10" if host == "inside.example" else "93.184.216.34", 0))]


def test_web():
    asked.clear()
    web = Web("http://searx", httpx.MockTransport(world), names)
    tools = build_web(web)
    ask = lambda name, **a: run(tools, Call(name=name, arguments=a))  # noqa: E731
    assert "only a page that web_search found" in ask("read_page", url="https://a.example/1", words="x")["text"] and not asked
    got = ask("web_search", query="cache limit fix")
    assert [s["url"] for s in got["sources"]] == ["https://a.example/1", "https://b.example/home", "https://c.example/pdf", "https://d.example/4"]
    assert "raise the cache limit" in got["sources"][0]["text"] and "evil" not in str(got) and "menu" not in str(got)
    assert got["sources"][1]["text"] == "snippet" and not any("inside.example" in a for a in asked)       # a way into the home network
    assert "raise the cache limit" in ask("read_page", url="https://a.example/1", words="cache limit")["sources"][0]["text"]
    # nothing private can be put in an address
    n = len(asked)
    assert not ask("read_page", url="https://a.example/1?key=SECRET", words="x")["ok"] and len(asked) == n


@pytest.mark.parametrize("ip, public", [("8.8.8.8", True), ("10.43.0.1", False), ("192.168.1.1", False), ("127.0.0.1", False), ("100.100.1.1", False),
                                        ("169.254.169.254", False), ("::1", False), ("fd00::1", False)])
def test_is_public(ip, public):
    assert is_public("x", lambda *_: [(0, 0, 0, "", (ip, 0))]) is public
    assert not is_public("x", lambda *_: [(0, 0, 0, "", ("8.8.8.8", 0)), (0, 0, 0, "", ("10.0.0.1", 0))])


def test_passage():
    assert passage("short", "x", 100) == "short"
    assert "needle" in passage("\n".join(["hay " * 10] * 200 + ["the needle is here"] + ["hay " * 10] * 50), "needle", 500)


def test_files_tab(docs, tmp_path):
    repo = tmp_path / "homelab"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs/a.md").write_text("# A\npassword: hunter22")
    (repo / ".env").write_text("X=1")
    for a in (["init", "-q"], ["add", "-A", "-f"]):
        subprocess.run(["git", "-C", str(repo), *a], check=True)
    files = Files(Repos(str(tmp_path)), docs)
    names = lambda path: [e["name"] for e in files.browse(path)["entries"]]  # noqa: E731
    assert names("") == ["repos", "documentation"] and names("repos") == ["homelab"] and names("repos/homelab") == ["docs"]
    assert files.browse("repos/homelab/docs/a.md")["text"] == "# A\npassword: [hidden]"
    assert names("documentation") == ["k3s", "kubernetes", "linux"] and names("documentation/linux") == ["examples", "manuals"]
    page = files.browse("documentation/kubernetes/tasks/drain")
    assert page["title"] == "Safely Drain a Node" and page["url"].startswith("https://kubernetes.io/") and "evict all" in page["text"]
    assert "report file system" in files.browse("documentation/linux/manuals/df.1")["text"]
    for bad in ("repos/homelab/.env", "repos/homelab/nope", "repos/../x", "repos/nope", "etc", "documentation/nope", "repos/homelab/docs/../../x"):
        with pytest.raises(ToolError):
            files.browse(bad)
    web = TestClient(create_app({}, files))
    assert web.get("/browse").json()["path"] == "" and web.get("/browse", params={"path": "etc"}).status_code == 404
    assert TestClient(create_app({})).get("/browse").status_code == 404            # not in the part with internet
