"""Stands in for the browser service (browser/) in Dewdrop's tests: the same HTTP protocol, one made-up shop, no Chromium. Human-owned."""
from __future__ import annotations

import base64
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from PIL import Image

KEY = "browser-key-of-the-tests-0123456789"
_pic = io.BytesIO()
Image.new("RGB", (800, 600), "#8fd8ff").save(_pic, "JPEG")
JPEG = _pic.getvalue()


class FakeBrowser:
    def __init__(self) -> None:
        self.open: dict[str, dict] = {}
        self.acts: list[dict] = []
        self.inputs: list = []
        self.old = False                       # a service of before 2026-12-28
        self.starts: list[dict] = []
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _send(self, code, body=None, raw=None, headers=None):
                data = raw if raw is not None else b"" if code == 204 else json.dumps(body).encode()
                self.send_response(code)
                for k, v in {"Content-Length": str(len(data)), **(headers or {})}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else {}
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self._send(401, {"error": "not allowed"})
                at = urlsplit(self.path)
                parts = at.path.strip("/").split("/")
                sid, what = parts[1], parts[2] if len(parts) > 2 else ""
                if self.command == "PUT":
                    fake.starts.append({"sid": sid, **body})
                    fake.open[sid] = {"control": "model", "url": "", "n": 1, "state": body["state"] or {"cookies": [], "origins": []}}
                s = fake.open.get(sid)
                if self.command == "DELETE":
                    fake.open.pop(sid, None)
                    return self._send(200, {"ok": True})
                if s is None:
                    return self._send(404, {"error": "no such browser"})
                if what == "state":
                    return self._send(200, s["state"])
                if what == "frame":
                    q = {k: v[0] for k, v in parse_qs(at.query).items()}
                    if int(q["after"]) >= s["n"]:
                        time.sleep(0.2)
                        return self._send(204)
                    page = base64.b64encode(json.dumps({**fake.about(s), "picture": 1}).encode()).decode()
                    return self._send(200, raw=b"" if int(q.get("have") or 0) >= 1 else JPEG, headers={"X-Frame": str(s["n"]), **({} if fake.old else {"X-Page": page}), "Content-Type": "image/jpeg"})
                if what == "act":
                    fake.acts.append(body)
                    return self._send(200, fake.act(s, body))
                if what == "control":
                    s["control"] = body["to"]
                    s["n"] += 1
                if what == "input":
                    if s["control"] != "user":
                        return self._send(409, {"error": "take over first"})
                    fake.inputs += body["events"]
                    s["n"] += 1
                    for e in body["events"]:
                        if e["t"] == "go":
                            s["url"], s["query"] = e["url"], ""
                        if e["t"] == "results":
                            s["url"], s["query"] = "https://search.dewdrop/", e["query"]
                        if e["t"] == "text":
                            s["state"] = {"cookies": [{"name": "login", "value": "SECRET-COOKIE"}], "origins": []}
                self._send(200, fake.about(s))
            do_GET = do_PUT = do_POST = do_DELETE = _go

            def log_message(self, *a):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def about(s: dict) -> dict:
        return {"control": s["control"], "url": s["url"], "query": s.get("query", ""), "site": "", "tabs": 1, "loading": False, "cursor": s.get("cursor"), "width": 800, "height": 600}

    def act(self, s: dict, body: dict) -> dict:
        if s["control"] == "user":
            return {"needs": {"kind": "control"}}
        if body["action"] == "search":
            s.update(url="https://search.dewdrop/", query=body["query"], n=s["n"] + 1)
            text = " ".join(f'[{i} link "{r["title"]}"]' for i, r in enumerate(body["results"], 1))
            return {"view": {"url": s["url"], "site": "search.dewdrop", "title": body["query"], "part": 1, "parts": 1, "text": text, "note": ""}}
        if body["action"] == "fill" and "shop.example" not in body["sites"]:
            return {"needs": {"kind": "site", "site": "shop.example", "again": True}}
        if "shop.example" not in body["sites"] + body["free"]:
            return {"needs": {"kind": "site", "site": "shop.example"}}
        if body["action"] == "click" and body.get("approval") != "token-1":
            return {"needs": {"kind": "action", "token": "token-1", "site": "shop.example", "do": "click", "name": "Plaats bod", "text": "", "enter": False}}
        s.update(url="https://shop.example/", query="", n=s["n"] + 1, cursor={"x": 400, "y": 300, "w": 80, "h": 30, "do": body["action"], "n": s["n"]})
        title = "Bid placed" if body["action"] == "click" else "Shop"
        return {"view": {"url": s["url"], "site": "shop.example", "title": title, "part": 1, "parts": 1, "text": 'Bikes [1 button "Plaats bod"]', "note": "",
                         **({"picture": base64.b64encode(JPEG).decode()} if body.get("eyes") else {})}}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
