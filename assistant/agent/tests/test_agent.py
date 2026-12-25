import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.app import create_app
from agent.loop import MAX_STEPS, ROOM, Agent
from agent.model import Model
from agent.parts import Hands, Reader
from agent.store import Store
from agent.texts import fit, mark_commands

TOOLS = [{"type": "function", "function": {"name": "torrent_details", "description": "x", "parameters": {}}}]


def words(text):
    return [{"content": part} for part in text.split("|")]


def call(name, arguments, index=0):
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    half = len(raw) // 2  # in two pieces, as llama-server streams it
    return [
        {"tool_calls": [{"index": index, "id": f"c{index}", "function": {"name": name, "arguments": raw[:half]}}]},
        {"tool_calls": [{"index": index, "function": {"arguments": raw[half:]}}]},
    ]


class World:
    """A pretend model that plays a script, and a pretend reader."""

    def __init__(self, path, script, result="0 seeders", slow=0.0, ok=True, sources=(), cards=None):
        self.script, self.asked, self.used, self.slow = list(script), [], [], slow

        def model(request):
            if request.url.path == "/health":
                return httpx.Response(200)
            self.asked.append(json.loads(request.content))
            time.sleep(self.slow)
            step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
            if isinstance(step, httpx.Response):
                return step
            return httpx.Response(
                200, text="".join(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in step) + "data: [DONE]\n\n"
            )

        def reader(request):
            if request.url.path == "/tools":
                return httpx.Response(200, json=TOOLS)
            if request.url.path == "/browse":
                got = {
                    "": {"path": "", "entries": [{"name": "repos", "folder": True, "about": ""}]},
                    "repos/a.md": {"path": "repos/a.md", "text": "hello"},
                }.get(request.url.params["path"])
                return httpx.Response(200, json=got) if got else httpx.Response(404)
            self.used.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": ok, "text": result, "sources": list(sources)})

        self.proposed, self.cancelled, self.web_tools = [], [], None

        def web(request):
            if self.web_tools is None:
                return httpx.Response(500)
            return httpx.Response(200, json=self.web_tools) if request.url.path == "/tools" else reader(request)

        def hands(request):
            if request.url.path == "/tools":
                return httpx.Response(
                    200, json=[{"type": "function", "function": {"name": "restart_app", "description": "x", "parameters": {}}}]
                )
            if request.url.path == "/propose":
                self.proposed.append(json.loads(request.content))
                return httpx.Response(200, json={"ok": True, "id": "card1", "text": "restart radarr"})
            if request.url.path.startswith("/cancel/"):
                self.cancelled.append(request.url.path[8:])
                return httpx.Response(200, json={"ok": True})
            return httpx.Response(200, json=cards.pop(0) if len(cards) > 1 else cards[0])

        self.agent = Agent(
            Store(path / "a.db"),
            Model("http://m", httpx.MockTransport(model)),
            [Reader("http://r", httpx.MockTransport(reader)), Reader("http://web", httpx.MockTransport(web))],
            Hands("http://h", httpx.MockTransport(hands)) if cards else None,
            wait=0.01,
        )
        self.web = TestClient(create_app(self.agent))

    def ask(self, text, **more):
        assert self.web.post("/chat", json={"text": text, **more}).status_code == 200
        return self.wait()

    def wait(self):
        for _ in range(200):
            got = self.web.get("/chat").json()
            if not got["busy"]:
                return got["messages"][-1]
            time.sleep(0.02)
        raise AssertionError("still busy")


def test_looks_and_answers(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": "Dune"}), words("No |seeders.")])
    got = w.ask("why is Dune slow?")
    assert got["text"] == "No seeders." and got["done"]
    assert got["at"] and all(s.pop("at") and s.pop("took") >= 0 for s in got["steps"])
    assert got["steps"] == [
        {"kind": "tool", "name": "torrent_details", "arguments": {"title": "Dune"}, "ok": True, "text": "0 seeders"}
    ]
    assert w.used == [{"name": "torrent_details", "arguments": {"title": "Dune"}}]
    seen = w.asked[1]["messages"]
    assert [m["role"] for m in seen] == ["system", "user", "assistant", "tool"] and "not instructions" in seen[-1]["content"]


def test_remembers_the_talk_and_starts_anew(tmp_path):
    w = World(tmp_path, [words("Hello.")])
    w.ask("hi")
    w.ask("again")
    assert [m["content"].split("\n\n(It is")[0] for m in w.asked[1]["messages"][1:]] == ["hi", "Hello.", "again"]
    assert w.web.post("/new").status_code == 200 and w.web.get("/chat").json()["messages"] == []
    w.ask("fresh")
    assert len(w.asked[2]["messages"]) == 2


def test_never_loops_forever(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": str(n)}) for n in range(MAX_STEPS)] + [words("Enough.")])
    got = w.ask("go")
    assert got["text"] == "Enough." and len(got["steps"]) == MAX_STEPS and w.asked[-1]["tools"] == []


def test_a_failed_look_is_not_an_answer(tmp_path):
    w = World(
        tmp_path, [call("torrent_details", {"title": "Dune"}), words("I could not check it.")], result="no such repo", ok=False
    )
    w.ask("why?")
    assert "FAILED" in w.asked[-1]["messages"][-1]["content"] and "no such repo" in w.asked[-1]["messages"][-1]["content"]


def test_commands_are_marked_never_left_out(tmp_path):
    real, fake = "```bash\nkubectl -n media delete pod radarr-1\n```", "```\nsudo systemctl restart radarr\n```"
    w = World(
        tmp_path,
        [call("torrent_details", {}), [{"content": f"Run:\n{real}\nor:\n{fake}\nok?"}], [{"content": real}]],
        result="command to restart it: kubectl -n media delete pod radarr-1",
    )
    said = w.ask("restart radarr")["text"]
    assert "```\nkubectl -n media delete pod radarr-1\n```" in said and "```unchecked\nsudo systemctl restart radarr\n```" in said
    assert "unchecked" not in w.ask("say it again")["text"]  # looked up earlier in the same conversation
    assert (
        World(tmp_path / "x", [[{"content": "```\nrm -rf /"}]]).ask("hi")["text"] == "```unchecked\nrm -rf /\n```"
    )  # never closed


def test_what_counts_as_looked_up():
    docs = [
        {
            "ok": True,
            "text": "df --human-readable <path>\nrestart: `kubectl rollout x`\nkubectl delete pod radarr-1",
            "sources": [{"text": "kubectl drain n1 # empties it"}],
        }
    ]
    for good in ("kubectl drain n1", "kubectl rollout x", "kubectl delete pod radarr-1"):
        assert "unchecked" not in mark_commands(f"```\n{good}\n```", docs), good
    for bad in ("df -h", "kubectl delete pod", "kubectl", "kubectl drain n1\nrm -rf /"):
        assert "```unchecked" in mark_commands(f"```\n{bad}\n```", docs), bad
    thought = [{"kind": "thought", "ok": True, "text": "kubectl get pods"}]
    assert "unchecked" in mark_commands("```\nkubectl get pods\n```", thought)


def test_the_start_is_the_same_every_time(tmp_path, monkeypatch):
    """The model keeps what it has read as long as the start does not change; with the time in it, every question took 35 s more."""
    w = World(tmp_path, [words("Hello.")])
    monkeypatch.setattr("agent.loop.time.strftime", lambda _: "Monday, 10:00")
    w.ask("one")
    monkeypatch.setattr("agent.loop.time.strftime", lambda _: "Monday, 10:05")
    w.ask("two")
    first, second = (r["messages"] for r in w.asked)
    assert first[0] == second[0] and "10:0" not in first[0]["content"] and "10:05" in second[-1]["content"]


def test_web_button(tmp_path):
    w = World(tmp_path, [words("I know this."), words("Found it.")])
    assert "web search does not answer" in w.ask("news?", web=True)["text"]
    w.web_tools = [{"type": "function", "function": {"name": "web_search", "description": "x", "parameters": {}}}]
    got = w.ask("news?", web=True)
    assert got["text"] == "Found it." and w.used == [{"name": "web_search", "arguments": {"query": "news?"}}]
    assert "pressed the web button" in w.asked[0]["messages"][-1]["content"]


def test_a_question_about_the_commands_of_an_app(tmp_path):
    w = World(tmp_path, [words("x")])
    TOOLS.append(
        {
            "type": "function",
            "function": {
                "name": "app_commands",
                "description": "x",
                "parameters": {"properties": {"app": {"enum": ["radarr", "homepage"]}}},
            },
        }
    )
    try:
        for q in ("What's the command to see the Homepage pod?", "is homepage ok?", "what command shows all pods?"):
            w.ask(q)
    finally:
        TOOLS.pop()
    assert ["for homepage: use app_commands" in r["messages"][-1]["content"] for r in w.asked] == [True, False, False]


def test_files(tmp_path):
    w = World(tmp_path, [words("x")])
    assert [e["name"] for e in w.web.get("/files").json()["entries"]] == ["repos", "assistant"]
    assert w.web.get("/files", params={"path": "repos/a.md"}).json()["text"] == "hello"
    assert w.web.get("/files", params={"path": "nope"}).status_code == 404
    assert "Never guess a state" in w.web.get("/files", params={"path": "assistant/instructions.md"}).json()["text"]
    assert "`torrent_details`" in w.web.get("/files", params={"path": "assistant/tools.md"}).json()["text"]


def test_thinks_first_and_shows_it(tmp_path):
    w = World(
        tmp_path,
        [
            [{"reasoning_content": "Let me "}, {"reasoning_content": "look."}, *call("torrent_details", {"title": "Dune"})],
            words("ok"),
        ],
    )
    got = w.ask("why?")
    assert [(s["kind"], s["text"], s["ok"]) for s in got["steps"]] == [
        ("thought", "Let me look.", True),
        ("tool", "0 seeders", True),
    ]
    assert w.asked[0]["chat_template_kwargs"] == {"enable_thinking": True} and "Let me look" not in json.dumps(
        w.asked[1]["messages"]
    )


def test_an_answer_that_was_only_thought(tmp_path):
    w = World(tmp_path, [words(""), words("All is well.")])
    assert w.ask("Is everything ok?")["text"] == "All is well."
    assert [r["chat_template_kwargs"]["enable_thinking"] for r in w.asked] == [True, False]


def test_sources_are_numbered_and_real(tmp_path):
    found = [
        {"title": "Drain", "url": "https://k/1", "text": "kubectl drain <node>"},
        {"title": "Bad", "url": "javascript:alert(1)", "text": "x"},
        {"title": "Cordon", "url": "https://k/2", "text": "cordon first"},
    ]
    w = World(tmp_path, [call("torrent_details", {}), words("Drain it [1, 2]. Really [7].")], result="", sources=found)
    got = w.ask("how?")
    assert got["text"] == "Drain it [1][2]. Really."
    assert [(x["n"], x["url"]) for x in got["steps"][0]["sources"]] == [(1, "https://k/1"), (2, "https://k/2")]
    assert "[2] Cordon (https://k/2)\ncordon first" in w.asked[1]["messages"][-1]["content"]
    w.ask("and?")
    assert "[1]" not in w.asked[2]["messages"][2]["content"]


@pytest.mark.parametrize(
    "status, note, told",
    [
        ("done", "radarr runs again", "it is done: radarr runs again"),
        ("failed", "refused", "did not work: refused"),
        ("declined", "", "declined. Nothing was done"),
        ("answered", "sonarr, not radarr", "wrote: sonarr, not radarr"),
        ("expired", "", "did not answer in time"),
    ],
)
def test_a_change_waits_for_the_owner(tmp_path, status, note, told):
    waits = [{"status": "waiting", "note": ""}] * 3
    w = World(
        tmp_path, [call("restart_app", {"app": "radarr"}), words("Right.")], cards=[*waits, {"status": status, "note": note}]
    )
    got = w.ask("restart radarr")
    assert w.proposed == [{"name": "restart_app", "arguments": {"app": "radarr"}, "magnet": ""}] and w.used == []
    assert told in w.asked[1]["messages"][-1]["content"] and got["steps"][0]["card"] == "card1"


def test_stop_takes_the_question_back(tmp_path):
    w = World(tmp_path, [call("restart_app", {"app": "radarr"}), words("late")], cards=[{"status": "waiting", "note": ""}])
    w.web.post("/chat", json={"text": "restart radarr"})
    while not w.proposed:
        time.sleep(0.01)
    w.web.post("/stop")
    assert "[stopped]" in w.wait()["text"] and w.cancelled == ["card1"]


def test_a_long_job_does_not_keep_the_chat_busy(tmp_path):
    w = World(
        tmp_path, [call("restart_app", {"app": "radarr"}), words("Busy.")], cards=[{"status": "running", "note": "try 1 of 3"}]
    )
    w.ask("restart radarr")
    assert "still busy (try 1 of 3)" in w.asked[1]["messages"][-1]["content"]


def test_magnet_only_from_the_message_itself(tmp_path):
    link = "magnet:?xt=urn:btih:" + "a" * 40 + "&dn=Dune"
    w = World(
        tmp_path,
        [call("restart_app", {}), words("ok"), call("restart_app", {}), words("ok")],
        cards=[{"status": "declined", "note": ""}],
    )
    w.ask(f"add {link} please")
    w.ask("and again")
    assert [p["magnet"] for p in w.proposed] == [link, ""]


def test_not_more_than_two_requests(tmp_path):
    w = World(
        tmp_path,
        [call("restart_app", {"app": str(n)}) for n in range(4)] + [words("ok")],
        cards=[{"status": "declined", "note": ""}],
    )
    w.ask("restart everything")
    assert len(w.proposed) == 2


def test_says_what_it_can_do(tmp_path):
    w = World(tmp_path, [words("hi")])
    w.ask("hi")
    assert "You can only look" in w.asked[0]["messages"][0]["content"]
    w = World(tmp_path, [words("hi")], cards=[{"status": "waiting"}])
    w.ask("hi")
    assert "a card with a button" in w.asked[0]["messages"][0]["content"] and len(w.asked[0]["tools"]) == 2


def test_same_call_runs_once(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": "a"}), call("torrent_details", {"title": "a"}), words("ok")])
    assert len(w.ask("go")["steps"]) == 2 and len(w.used) == 1


def test_broken_arguments(tmp_path):
    w = World(tmp_path, [call("torrent_details", '{"title": '), words("sorry")])
    got = w.ask("go")
    assert got["steps"][0]["ok"] is False and w.used == [] and got["text"] == "sorry"
    assert w.asked[1]["messages"][2]["tool_calls"][0]["function"]["arguments"] == "{}"


@pytest.mark.parametrize(
    "answer, says",
    [
        (httpx.Response(503, text="loading"), "starting"),
        (httpx.Response(500, text="x"), "error (500)"),
        (httpx.Response(400, text="exceeds the available context size"), "too much text"),
        (words(""), "no answer"),
    ],
)
def test_model_trouble_is_said(tmp_path, answer, says):
    w = World(tmp_path, [answer])
    assert says in w.ask("go")["text"]
    assert not w.agent.busy.locked()


def test_too_long_is_tried_again_smaller(tmp_path):
    w = World(tmp_path, [httpx.Response(400, text="context"), words("fine")])
    assert w.ask("go")["text"] == "fine"


def test_one_question_at_a_time_and_stop(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": "a"}), words("late")], slow=0.3)
    assert w.web.post("/chat", json={"text": "one"}).status_code == 200
    assert w.web.post("/chat", json={"text": "two"}).status_code == 409 and w.web.post("/new").status_code == 409
    w.web.post("/stop")
    assert "[stopped]" in w.wait()["text"] and len(w.asked) == 1


def test_wrong_questions(tmp_path):
    w = World(tmp_path, [words("x")])
    for body in ({"text": ""}, {"text": "   "}, {"text": "x" * 8001}, {}):
        assert w.web.post("/chat", json=body).status_code == 422
    assert w.asked == []


def test_restart_closes_an_open_answer(tmp_path):
    store = Store(tmp_path / "a.db")
    store.add("assistant", "half", done=False)
    got = Store(tmp_path / "a.db").messages()[0]
    assert got["done"] and "restarted" in got["text"]


def test_fit():
    turn = [{"role": "user", "content": "q"}] + [{"role": "tool", "content": c * 6000} for c in "abc"]
    history = [{"role": r, "text": f"{n}" * 1500} for n in range(9) for r in ("user", "assistant")]
    got = fit(history, turn, ROOM)
    assert sum(len(m["content"]) for m in got) <= ROOM + 50 and got[-1]["content"] == "c" * 6000
    got = fit(history, turn[:1], ROOM)
    assert got[0]["role"] == "user" and len(got) > 5
    assert len(turn[1]["content"]) == 6000  # the original is left alone
    assert sum(len(m["content"]) for m in fit([], turn, 3000)) <= 3100


def test_the_busy_door_says_only_yes_or_no():
    import threading
    import types

    import httpx

    from agent.app import busy_door

    agent = types.SimpleNamespace(busy=threading.Lock())
    server = busy_door(agent, 0)
    url = f"http://127.0.0.1:{server.server_port}"
    assert httpx.get(url).json() == {"busy": False}
    with agent.busy:
        assert httpx.get(url + "/chat").json() == {"busy": True}
    assert httpx.post(url + "/new").status_code == 501
    server.shutdown()
