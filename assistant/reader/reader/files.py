"""The files tab: what the assistant can read, as folders. The same locks as its tools: what is closed to it is not listed here."""

from __future__ import annotations

from .docs import Docs
from .registry import ToolError, clean
from .repos import Repos

LONGEST = 300_000


class Files:
    """One tree of folders with the repos and the documentation."""

    def __init__(self, repos: Repos, docs: Docs) -> None:
        self.repos, self.docs = repos, docs

    def browse(self, path: str) -> dict:
        """A folder: {"path", "entries": [{"name", "folder", "about"}]}. A file: {"path", "text"}, with "url" for documentation."""
        path = path.strip("/")
        top, _, rest = path.partition("/")
        if not path:
            repos = len(self.repos.names())
            return {
                "path": "",
                "entries": [
                    {"name": "repos", "folder": True, "about": f"{repos} local clone{'' if repos == 1 else 's'}"},
                    {"name": "documentation", "folder": True, "about": "Kubernetes, k3s and Linux"},
                ],
            }
        if top == "repos":
            repo, _, inside = rest.partition("/")
            if not repo:
                return {"path": path, "entries": [{"name": n, "folder": True, "about": ""} for n in self.repos.names()]}
            names = self.repos._files(repo)
            if inside in names:
                return {"path": path, "text": clean(self.repos.whole(repo, inside), LONGEST)}
            return self._folder(path, inside, dict.fromkeys(names, ""))
        if top == "documentation":
            pages = self.docs.pages()
            if rest in pages:
                title, url, text = self.docs.page(rest)
                if not any(p.startswith(rest + "/") for p in pages):
                    return {"path": path, "title": title, "url": url, "text": clean(text, LONGEST)}
            if rest.endswith("/about") and rest.removesuffix("/about") in pages:  # a page that is a folder too
                title, url, text = self.docs.page(rest.removesuffix("/about"))
                return {"path": path, "title": title, "url": url, "text": clean(text, LONGEST)}
            got = self._folder(path, rest, {p: v[0] for p, v in pages.items()})
            if rest in pages:
                got["entries"].insert(0, {"name": "about", "folder": False, "about": pages[rest][0]})
            return got
        raise ToolError("no such folder")

    @staticmethod
    def _folder(path: str, inside: str, files: dict[str, str]) -> dict:
        """What is directly inside a folder, from a flat list of paths with a remark for each."""
        start = inside + "/" if inside else ""
        count: dict[str, int] = {}
        single: dict[str, str] = {}
        for f, about in files.items():
            if not f.startswith(start):
                continue
            head, slash, _ = f[len(start) :].partition("/")
            if slash:
                count[head] = count.get(head, 0) + 1
            else:
                single[head] = about
        if not count and not single:
            raise ToolError("no such folder")
        folders = [{"name": n, "folder": True, "about": f"{c} file{'' if c == 1 else 's'}"} for n, c in sorted(count.items())]
        return {
            "path": path,
            "entries": folders + [{"name": n, "folder": False, "about": a} for n, a in sorted(single.items()) if n not in count],
        }
