"""Reading the local clones. Only files git tracks or would track: ignored files (.env), .git and links stay closed."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path

from .registry import ToolError

CLOSED = [".env*", "*.pem", "*.key", "*.kubeconfig", "kubeconfig*", "id_rsa*", "id_ed25519*", "*.p12", "*.kdbx", ".git"]
MAX_FILE = 1_000_000


class Repos:
    """The local clones in one folder."""

    def __init__(self, root: str) -> None:
        self.root = Path(os.path.realpath(root))

    def names(self) -> list[str]:
        """Every folder with a git repo in it."""
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if os.path.exists(p / ".git") and not p.is_symlink())

    def _files(self, repo: str) -> list[str]:
        """The files that may be read. Everything else in this class asks here first."""
        if repo not in self.names():
            raise ToolError(f"no such repo; there are: {', '.join(self.names()) or 'none'}")
        # the clone's own git settings are not trusted: no fsmonitor program, no settings from the user or system
        run = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(self.root / repo),
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
            ],
            capture_output=True,
            timeout=20,
            check=False,
            env={
                "PATH": os.environ.get("PATH", ""),
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_CONFIG_SYSTEM": "/dev/null",
                "GIT_OPTIONAL_LOCKS": "0",
                "HOME": "/nonexistent",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "safe.directory",
                "GIT_CONFIG_VALUE_0": "*",
            },
        )
        if run.returncode:
            raise ToolError("git could not list this repo")
        found = {f for f in run.stdout.decode(errors="replace").split("\0") if f}
        return sorted(f for f in found if not any(fnmatch.fnmatch(part.lower(), c) for part in f.split("/") for c in CLOSED))

    def _open(self, repo: str, name: str) -> str:
        """The text of one file. Not through a link, not too large, and only text."""
        path = self.root / repo / name
        if os.path.realpath(path) != str(path) or not path.is_file():  # a link anywhere in the path
            raise ToolError("that file cannot be opened")
        if path.stat().st_size > MAX_FILE:
            raise ToolError("that file is too large")
        data = path.read_bytes()
        if b"\0" in data[:4096]:
            raise ToolError("that is not a text file")
        return data.decode(errors="replace")

    def list_files(self, repo: str, folder: str = "") -> str:
        """What is directly inside a folder, with the number of files in each folder below it."""
        folder = folder.strip("/").removeprefix("./")
        files = [f for f in self._files(repo) if not folder or f.startswith(folder + "/")]
        if not files:
            raise ToolError("no such folder")
        skip = len(folder) + 1 if folder else 0
        seen: dict[str, int] = {}
        for f in files:
            head, slash, _ = f[skip:].partition("/")
            seen[head + slash] = seen.get(head + slash, 0) + 1
        return "\n".join(f"{n} ({c} files)" if n.endswith("/") else n for n, c in sorted(seen.items())[:200])

    def whole(self, repo: str, path: str) -> str:
        """A complete file, for the files tab."""
        if path not in self._files(repo):
            raise ToolError("no such file")
        return self._open(repo, path)

    def read_file(self, repo: str, path: str, start_line: int = 1) -> str:
        """120 lines with their numbers: enough to be useful, short enough for the model."""
        path = path.strip().removeprefix("./").removeprefix(repo + "/")
        if path not in self._files(repo):
            raise ToolError("no such file, or it is closed to the assistant")
        lines = self._open(repo, path).splitlines()
        part = lines[start_line - 1 : start_line + 119]
        if not part:
            raise ToolError(f"the file has {len(lines)} lines")
        head = f"{repo}/{path}, lines {start_line} to {start_line + len(part) - 1} of {len(lines)}"
        return head + "\n" + "\n".join(f"{n}: {line[:300]}" for n, line in enumerate(part, start_line))

    def search_files(self, repo: str, words: str, under: str = "", limit: int = 30) -> str:
        """Lines that have all these words. At most five for each file, so one file cannot fill the answer."""
        want = words.lower().split()
        if not want:
            raise ToolError("no words to search for")
        hits, files = [], 0
        for f in self._files(repo):
            if under and not f.startswith(under):
                continue
            try:
                lines = self._open(repo, f).splitlines()
            except (ToolError, OSError):
                continue
            here = [f"{f}:{n}: {line.strip()[:200]}" for n, line in enumerate(lines, 1) if all(w in line.lower() for w in want)]
            files += bool(here)
            hits += here[:5]
        if not hits:
            return "nothing found with all of those words on one line"
        more = f"\n[{len(hits) - limit} more lines]" if len(hits) > limit else ""
        return f"found in {files} files\n" + "\n".join(hits[:limit]) + more

    def find_incident(self, words: str) -> str:
        """Earlier incident files, best match first: a file counts one point per word it has, more when it is in the title."""
        want = [w for w in words.lower().split() if len(w) > 2]
        if not want:
            raise ToolError("use at least one word of three letters")
        found = []
        for f in self._files("homelab"):
            if not f.startswith("docs/incidents/2") or not f.endswith(".md"):
                continue
            text = self._open("homelab", f)
            title = next((line.lstrip("# ") for line in text.splitlines() if line.startswith("#")), f)
            score = sum((w in text.lower()) + 3 * (w in (title + f).lower()) for w in want)
            if score:
                found.append((score, f, title))
        found.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return "\n".join(f"{f}: {title[:150]}" for _, f, title in found[:6]) or "no earlier incident with those words"
