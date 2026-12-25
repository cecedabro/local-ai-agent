"""Makes the documentation file: build_docs.py OUT K8S_DOCS K3S_DOCS TLDR_PAGES MAN_DIR. Runs only while the image is built."""

import re
import sqlite3
import sys
from pathlib import Path

PIECE = 1500
# examples only of commands with a manual page here, and of these: thousands of unknown programs would hide the useful ones
ALSO = re.compile(
    r"(git|kubectl|helm|docker|crictl|ctr|etcdctl|tmux|jq|yq|gh|vim|nano|k9s|flux|k3s|nvidia-smi|htop|ncdu|wget|unzip|watch|make)(-.*)?"
)


def pieces(text: str) -> list[tuple[str, str]]:
    """(heading, text) parts of about one screen, split at headings and then at empty lines."""
    out, heading, part, code = [], "", "", False

    def add() -> None:
        nonlocal part
        if len(part.strip()) > 40:
            out.append((heading, part.strip()))
        part = ""

    for block in re.split(r"\n{2,}", text):
        first = block.split("\n", 1)[0]
        if not code and (m := re.match(r"#{1,4} +(.+?)(?: *\{#.*\})?$", first)):
            add()
            heading = m[1].strip()
        if len(part) + len(block) > PIECE:
            add()
        part += block[: 3 * PIECE] + "\n\n"
        code ^= block.count("```") % 2 == 1
    add()
    return out


def hugo(text: str) -> tuple[str, str]:
    """(title, text) of a page from the Kubernetes or k3s website, without the codes of their website builder."""
    title = ""
    if m := re.match(r"---\n(.*?)\n---\n", text, re.S):
        if t := re.search(r"^(?:title|linkTitle): *[\"']?(.+?)[\"']? *$", m[1], re.M):
            title = t[1]
        text = text[m.end() :]
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\{\{[<%] *glossary_tooltip[^>%]*?text=\"([^\"]+)\"[^>%]*[>%]\}\}", r"\1", text)
    text = re.sub(r"\{\{[<%] *(?:heading|glossary_tooltip) *(?:term_id=)?\"([^\"]+)\".*?[>%]\}\}", r"\1", text)
    text = re.sub(r"\{\{[<%].*?[>%]\}\}", "", text)
    text = re.sub(r"^(?:import|export) .*$", "", text, flags=re.M)
    return title or next((x.lstrip("# ") for x in text.splitlines() if x.startswith("# ")), ""), text


def web_path(f: Path, root: Path) -> str:
    """Where a file is on the website: tasks/drain/_index.md becomes tasks/drain."""
    path = str(f.relative_to(root).with_suffix(""))
    return re.sub(r"(^|/)(_index|index)$", r"\1", path).strip("/")


def main(out: str, k8s: str, k3s: str, tldr: str, man: str) -> None:
    """Reads the four sources and writes the database. Stops with an error when a source is almost empty."""
    db = sqlite3.connect(out)
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(title, url UNINDEXED, body, part UNINDEXED, tokenize='porter unicode61')")
    count: dict[str, int] = {}

    def add(part: str, title: str, url: str, body: str) -> None:
        db.execute("INSERT INTO docs VALUES (?,?,?,?)", (title, url, body, part))
        count[part] = count.get(part, 0) + 1

    for f in sorted(Path(k8s).rglob("*.md")):
        where = web_path(f, Path(k8s))
        if where.startswith(("contribute", "reference/kubernetes-api", "reference/config-api", "test", "doc-contributor-tools")):
            continue
        title, text = hugo(f.read_text(errors="replace"))
        for heading, body in pieces(text):
            add(
                "kubernetes",
                f"Kubernetes: {title}" + (f", {heading}" if heading else ""),
                f"https://kubernetes.io/docs/{where}/",
                body,
            )
    for f in sorted([*Path(k3s).rglob("*.md"), *Path(k3s).rglob("*.mdx")]):
        where = web_path(f, Path(k3s))
        if where.startswith("release-notes"):
            continue
        title, text = hugo(f.read_text(errors="replace"))
        for heading, body in pieces(text):
            add("k3s", f"k3s: {title or where}" + (f", {heading}" if heading else ""), f"https://docs.k3s.io/{where}", body)
    manuals = {f.name.rsplit(".", 2)[0] for f in Path(man).glob("*/*.txt")}
    for folder in ("common", "linux"):
        for f in sorted((Path(tldr) / folder).glob("*.md")):
            if f.stem not in manuals and not ALSO.fullmatch(f.stem):
                continue
            text = re.sub(
                r"\{\{(.+?)\}\}",
                lambda m: re.sub(r"^\[(-\w)\|(--[\w-]+)\]$", r"\2", m[1]) if m[1].startswith("[-") else f"<{m[1]}>",
                f.read_text(),
            )
            add(
                "linux",
                f"Linux command {f.stem}: examples",
                f"https://github.com/tldr-pages/tldr/blob/main/pages/{folder}/{f.name}",
                text[:3000],
            )
    for f in sorted(Path(man).glob("*/*.txt")):  # <package>/<name>.<section>.txt
        name, section = f.stem.rsplit(".", 1)
        text = re.sub(r"\n([A-Z][A-Z /-]{2,40})\n", r"\n\n# \1\n\n", f.read_text(errors="replace"))
        for heading, body in pieces(text)[:60]:
            add(
                "linux",
                f"Linux manual {name}({section})" + (f", {heading.lower()}" if heading else ""),
                f"https://manpages.debian.org/bookworm/{f.parent.name}/{name}.{section}.en.html",
                re.sub(r"\n {3,}", "\n  ", body),
            )
    db.commit()
    db.execute("INSERT INTO docs(docs) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")
    print(count)
    assert count["kubernetes"] > 3000 and count["k3s"] > 150 and count["linux"] > 3000, "a part of the documentation is missing"


if __name__ == "__main__":
    main(*sys.argv[1:])
