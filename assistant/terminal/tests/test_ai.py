import time

from terminal import ai


def test_only_signed_in_and_from_our_page(site):
    c = site.client()
    assert c.get("/api/ai").status_code == 401
    for path in ("ask", "stop", "new"):
        assert c.post("/api/ai/" + path, json={"text": "x"}).status_code == 401
    site.register(c)
    site.login(c)
    other = c.post("/api/ai/ask", json={"text": "x"}, headers={"Origin": "https://evil.example"})
    assert other.status_code == 403 and site.agent.asked == []


def test_ask_and_read(site):
    c = site.client()
    site.register(c)
    site.login(c)
    assert c.post("/api/ai/ask", json={"text": "why is Dune slow?"}).status_code == 200
    assert c.post("/api/ai/ask", json={"text": "again"}).status_code == 409
    for _ in range(100):
        got = c.get("/api/ai").json()
        if not got["busy"]:
            break
        time.sleep(0.05)
    assert "no seeders" in got["messages"][-1]["text"] and site.agent.asked == ["why is Dune slow?"]
    # the agent gets the question only: no session, no Tailscale name
    assert not {"cookie", "tailscale-user-login", "authorization"} & {k.lower() for k in site.agent.headers}
    for body in ([], {}, "x"):
        assert c.post("/api/ai/ask", json=body).status_code == 422


def test_cards_only_for_the_owner(site):
    c = site.client()
    assert c.post("/api/ai/decide", json={"id": "c1", "answer": "approve"}).status_code == 401
    c = site.signed_in()
    site.agent.cards = [{"id": "c1", "title": "restart radarr", "status": "waiting", "note": ""}]
    assert c.get("/api/ai").json()["cards"][0]["title"] == "restart radarr"
    other = c.post("/api/ai/decide", json={"id": "c1", "answer": "approve"}, headers={"Origin": "https://evil.example"})
    assert other.status_code == 403 and c.post("/api/ai/decide", json=[]).status_code == 422 and site.agent.decided == []
    assert c.post("/api/ai/decide", json={"id": "c1", "answer": "approve", "extra": 1}).status_code == 200
    assert site.agent.decided == [{"id": "c1", "answer": "approve", "text": ""}]
    assert c.post("/api/ai/decide", json={"id": "c1", "answer": "approve"}).status_code == 409
    # the agent never gets the key, and cards it makes up itself are not shown
    c.post("/api/ai/ask", json={"text": "x"})
    assert "x-approve-key" not in {k.lower() for k in site.agent.headers}
    site.settings.approve_key = "wrong"
    assert c.get("/api/ai").json()["cards"] == []
    site.settings.hands_url = ""
    assert (
        "cards" not in c.get("/api/ai").json()
        and c.post("/api/ai/decide", json={"id": "c1", "answer": "approve"}).status_code == 503
    )


def test_agent_away_or_not_there(site):
    c = site.client()
    site.register(c)
    site.login(c)
    site.agent.server.shutdown()
    site.agent.server.server_close()
    assert c.get("/api/ai").status_code == 502
    site.settings.agent_url = ""
    assert c.get("/api/ai").status_code == 503


def test_redirects_are_not_followed():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = []

    class Away(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            seen.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/secret")
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Away)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert ai.call(f"http://127.0.0.1:{server.server_port}", "GET", "/chat")[0] == 502 and seen == ["/chat"]
    server.shutdown()


def test_files(site):
    assert site.client().get("/api/files").status_code == 401
    c = site.signed_in()
    assert c.get("/api/files").json()["entries"][0]["name"] == "repos"
    assert "Title" in c.get("/api/files", params={"path": "repos/homelab/it's here.md"}).json()["text"]
    assert (
        c.get("/api/files", params={"path": "../x?y=1&path=repos"}).status_code == 404
        and site.agent.paths[-1] == "../x?y=1&path=repos"
    )
    assert c.get("/api/files", params={"path": "x" * 501}).status_code == 422


def test_web_button(site):
    c = site.signed_in()
    assert c.post("/api/ai/ask", json={"text": "news?", "web": True}).status_code == 200 and site.agent.web == [True]
