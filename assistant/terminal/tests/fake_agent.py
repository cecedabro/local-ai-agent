"""A pretend agent for the page tests: fixed answers, with hostile text in them."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

EVIL = "<img src=x onerror=document.title='HACKED'><script>document.title='HACKED'</script>"
TORRENT = """Dune.2021.1080p.BluRay
  12% of 8.1 GB; 0 kB/s; seeders: 0 connected, 0 listed; added 2 hours ago
  why: it has no seeders
  another release would help: yes"""
ANSWER = """Dune is stuck because it has **no seeders**, so nobody can send you the file [1]. Another release would help.

## What you can do
*   **Wait**: use `torrent_details` later [1].
*   Try another release:
    1. search

| Release | Seeders |
|---|---|
| Dune 1080p | 44 |

To see the pod yourself:
```bash
kubectl -n media get pod -l app=qbittorrent
```"""


KEY = "test-key-" + "x" * 32
SOURCE = {"n": 1, "title": "Kubernetes: Safely Drain a Node", "url": "https://kubernetes.io/docs/tasks/drain/"}
THOUGHT = "The owner asks why Dune is slow. I should look at the torrent first, and only then say something about seeders."


FILES = {
    "": {
        "path": "",
        "entries": [
            {"name": "repos", "folder": True, "about": "1 local clone"},
            {"name": "documentation", "folder": True, "about": "Kubernetes"},
        ],
    },
    "repos": {"path": "repos", "entries": [{"name": "homelab", "folder": True, "about": ""}]},
    "repos/homelab": {
        "path": "repos/homelab",
        "entries": [{"name": "it's here.md", "folder": False, "about": ""}, {"name": "evil.md", "folder": False, "about": EVIL}],
    },
    "repos/homelab/it's here.md": {
        "path": "repos/homelab/it's here.md",
        "text": "# Title\n\nSome `code`.\n\n```bash\nls\n```\n\n[x](javascript:alert(1)) [y](https://example.org/)",
    },
    "repos/homelab/evil.md": {"path": "repos/homelab/evil.md", "text": EVIL + "\n\n- " + EVIL + "\n\n```\n" + EVIL + "\n```"},
}


class Fake:
    """The agent, and the part with the cards (/cards and /decide), which asks for a key."""

    def __init__(self) -> None:
        self.messages, self.asked, self.busy, self.cards, self.decided, self.paths, self.web = [], [], False, [], [], [], []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/cards":
                    return self.send(200, fake.cards) if self.headers.get("X-Approve-Key") == KEY else self.send(403, {})
                if self.path.startswith("/files?path="):
                    fake.paths.append(path := unquote(self.path.split("=", 1)[1]))
                    return self.send(200, FILES[path]) if path in FILES else self.send(404, {})
                self.send(200, {"messages": fake.messages, "busy": fake.busy, "model": True})

            def do_POST(self):
                fake.headers = dict(self.headers)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/decide":
                    if self.headers.get("X-Approve-Key") != KEY:
                        return self.send(403, {})
                    if fake.cards[0]["status"] != "waiting":
                        return self.send(409, {})
                    fake.decided.append(body)
                    fake.cards[0].update(
                        status={"approve": "done", "decline": "declined", "text": "answered"}[body["answer"]],
                        note=body["text"] or "radarr runs again",
                        updated=time.time(),
                    )
                elif self.path == "/chat":
                    if fake.busy:
                        return self.send(409, {})
                    fake.asked.append(body["text"])
                    fake.web.append(body["web"])
                    fake.busy = True
                    threading.Thread(target=fake.play, args=(body["text"],), daemon=True).start()
                elif self.path == "/new":
                    fake.messages = []
                self.send(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def play(self, text: str) -> None:
        evil = "evil" in text
        step = {
            "name": EVIL if evil else "torrent_details",
            "arguments": {"title": EVIL if evil else "Dune"},
            "ok": None,
            "text": "",
            "at": time.time(),
            "took": 0,
        }
        self.messages = [
            *self.messages,
            {"id": len(self.messages), "role": "user", "text": text, "steps": [], "done": True, "at": time.time()},
        ]
        thought = {"kind": "thought", "name": "thinking", "arguments": {}, "ok": None, "text": "", "at": time.time(), "took": 0}
        said = {"id": len(self.messages), "role": "assistant", "text": "", "steps": [thought], "done": False, "at": time.time()}
        self.messages = [*self.messages, said]
        for n in range(1, 9):
            time.sleep(0.15)
            thought["text"] = EVIL if evil else THOUGHT[: len(THOUGHT) * n // 8]
        thought.update(ok=True, took=1.2)
        if "restart" in text:
            step.update(name="restart_app", arguments={"app": "radarr"}, card="c1")
            self.cards = [
                {
                    "id": "c1",
                    "title": "restart radarr",
                    "lines": ["radarr is away for about a minute.", "Restarts: radarr-1"],
                    "reason": EVIL if evil else "Radarr does not answer.",
                    "status": "waiting",
                    "note": "",
                    "created": time.time(),
                    "updated": time.time(),
                    "left": 300,
                }
            ]
        step["at"] = time.time()
        said["steps"].append(step)
        while "restart" in text and self.cards[0]["status"] == "waiting":
            time.sleep(0.05)
        time.sleep(1.2)
        step.update(
            ok=True,
            text=EVIL if evil else TORRENT,
            took=1.2,
            sources=[{**SOURCE, "url": "javascript:alert(1)"} if evil else SOURCE],
        )
        answer = (
            EVIL + " [1]\n```\n" + EVIL + "\n```"
            if evil and "restart" not in text
            else "Radarr runs again."
            if "restart" in text
            else ANSWER
        )
        for n in range(1, 5):
            time.sleep(0.15)
            said["text"] = answer[: len(answer) * n // 4]
        said["done"] = True
        self.busy = False
