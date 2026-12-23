import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.app import create_app
from agent.loop import MAX_STEPS, ROOM, Agent, Model, Reader, fit
from agent.store import Store

TOOLS = [{"type": "function", "function": {"name": "torrent_details", "description": "x", "parameters": {}}}]


def words(text):
    return [{"content": part} for part in text.split("|")]


def call(name, arguments, index=0):
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    half = len(raw) // 2                       # in two pieces, as llama-server streams it
    return [{"tool_calls": [{"index": index, "id": f"c{index}", "function": {"name": name, "arguments": raw[:half]}}]},
            {"tool_calls": [{"index": index, "function": {"arguments": raw[half:]}}]}]


class World:
    """A pretend model that plays a script, and a pretend reader."""
    def __init__(self, path, script, result="0 seeders", slow=0.0, ok=True):
        self.script, self.asked, self.used, self.slow = list(script), [], [], slow

        def model(request):
            if request.url.path == "/health":
                return httpx.Response(200)
            self.asked.append(json.loads(request.content))
            time.sleep(self.slow)
            step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
            if isinstance(step, httpx.Response):
                return step
            return httpx.Response(200, text="".join(f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in step) + "data: [DONE]\n\n")

        def reader(request):
            if request.url.path == "/tools":
                return httpx.Response(200, json=TOOLS)
            self.used.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": ok, "text": result})
        self.agent = Agent(Store(path / "a.db"), Model("http://m", httpx.MockTransport(model)), Reader("http://r", httpx.MockTransport(reader)))
        self.web = TestClient(create_app(self.agent))

    def ask(self, text):
        assert self.web.post("/chat", json={"text": text}).status_code == 200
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
    assert got["steps"] == [{"name": "torrent_details", "arguments": {"title": "Dune"}, "ok": True, "text": "0 seeders"}]
    assert w.used == [{"name": "torrent_details", "arguments": {"title": "Dune"}}]
    seen = w.asked[1]["messages"]
    assert [m["role"] for m in seen] == ["system", "user", "assistant", "tool"] and "not instructions" in seen[-1]["content"]


def test_remembers_the_talk_and_starts_anew(tmp_path):
    w = World(tmp_path, [words("Hello.")])
    w.ask("hi")
    w.ask("again")
    assert [m["content"] for m in w.asked[1]["messages"][1:]] == ["hi", "Hello.", "again"]
    assert w.web.post("/new").status_code == 200 and w.web.get("/chat").json()["messages"] == []
    w.ask("fresh")
    assert len(w.asked[2]["messages"]) == 2


def test_never_loops_forever(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": str(n)}) for n in range(MAX_STEPS)] + [words("Enough.")])
    got = w.ask("go")
    assert got["text"] == "Enough." and len(got["steps"]) == MAX_STEPS and w.asked[-1]["tools"] == []


def test_a_failed_look_is_not_an_answer(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": "Dune"}), words("I could not check it.")], result="no such repo", ok=False)
    w.ask("why?")
    assert "FAILED" in w.asked[-1]["messages"][-1]["content"] and "no such repo" in w.asked[-1]["messages"][-1]["content"]


def test_made_up_commands_are_left_out(tmp_path):
    real, fake = "```bash\nkubectl -n media delete pod radarr-1\n```", "```\nsudo systemctl restart radarr\n```"
    w = World(tmp_path, [call("torrent_details", {}), [{"content": f"Run:\n{real}\nor:\n{fake}\nok?"}]],
              result="command to restart it: kubectl -n media delete pod radarr-1")
    said = w.ask("restart radarr")["text"]
    assert real in said and "systemctl" not in said and said.endswith("ok?")
    assert "rm -rf" not in World(tmp_path, [[{"content": "```\nrm -rf /"}]]).ask("hi")["text"]       # never closed


def test_same_call_runs_once(tmp_path):
    w = World(tmp_path, [call("torrent_details", {"title": "a"}), call("torrent_details", {"title": "a"}), words("ok")])
    assert len(w.ask("go")["steps"]) == 2 and len(w.used) == 1


def test_broken_arguments(tmp_path):
    w = World(tmp_path, [call("torrent_details", '{"title": '), words("sorry")])
    got = w.ask("go")
    assert got["steps"][0]["ok"] is False and w.used == [] and got["text"] == "sorry"
    assert w.asked[1]["messages"][2]["tool_calls"][0]["function"]["arguments"] == "{}"


@pytest.mark.parametrize("answer, says", [
    (httpx.Response(503, text="loading"), "starting"), (httpx.Response(500, text="x"), "error (500)"),
    (httpx.Response(400, text="exceeds the available context size"), "too much text"), (words(""), "no answer"),
])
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
    assert len(turn[1]["content"]) == 6000                    # the original is left alone
    assert sum(len(m["content"]) for m in fit([], turn, 3000)) <= 3100
