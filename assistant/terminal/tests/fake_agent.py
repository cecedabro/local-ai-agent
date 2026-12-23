"""A pretend agent for the page tests: fixed answers, with hostile text in them."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVIL = "<img src=x onerror=document.title='HACKED'><script>document.title='HACKED'</script>"
TORRENT = """Dune.2021.1080p.BluRay
  12% of 8.1 GB; 0 kB/s; seeders: 0 connected, 0 listed; added 2 hours ago
  why: it has no seeders
  another release would help: yes"""
ANSWER = """Dune is stuck because it has no seeders, so nobody can send you the file. Another release would help.

To see the pod yourself:
```bash
kubectl -n media get pod -l app=qbittorrent
```"""


class Fake:
    def __init__(self) -> None:
        self.messages, self.asked, self.busy = [], [], False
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
                self.send(200, {"messages": fake.messages, "busy": fake.busy, "model": True})

            def do_POST(self):
                fake.headers = dict(self.headers)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/chat":
                    if fake.busy:
                        return self.send(409, {})
                    fake.asked.append(body["text"])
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
        step = {"name": EVIL if evil else "torrent_details", "arguments": {"title": EVIL if evil else "Dune"}, "ok": None, "text": "",
                "at": time.time(), "took": 0}
        self.messages = [*self.messages, {"id": len(self.messages), "role": "user", "text": text, "steps": [], "done": True, "at": time.time()}]
        said = {"id": len(self.messages), "role": "assistant", "text": "", "steps": [step], "done": False, "at": time.time()}
        self.messages = [*self.messages, said]
        time.sleep(1.2)
        step.update(ok=True, text=EVIL if evil else TORRENT, took=1.2)
        time.sleep(0.6)
        said.update(text=EVIL + "\n```\n" + EVIL + "\n```" if evil else ANSWER, done=True)
        self.busy = False
