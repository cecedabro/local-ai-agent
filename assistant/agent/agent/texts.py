"""Work on texts, without network or state: what fits in the model's memory, and what may stay in its answer."""
from __future__ import annotations

import re


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + " [cut off]"


def length(messages: list[dict]) -> int:
    """The characters in all messages together."""
    return sum(len(m.get("content") or "") for m in messages)


def fit(history: list[dict], turn: list[dict], room: int) -> list[dict]:
    """What the model gets to see, in at most about `room` characters.

    turn: this question with its tool results. It goes first; long results are shortened, the oldest ones first.
    history: the earlier messages of the chat, as {"role", "text"}. As many of the newest as still fit.
    """
    turn = [dict(m) for m in turn]
    results = [m for m in turn if m["role"] == "tool"]
    for m in results[:-1]:                                     # the newest result stays whole the longest
        if length(turn) > room:
            m["content"] = cut(m["content"], 600)
    over = length(turn) - room
    if results and over > 0:
        newest = results[-1]
        newest["content"] = cut(newest["content"], max(600, len(newest["content"]) - over))

    left, kept = room - length(turn), []
    for m in reversed(history):
        text = cut(m["text"], 2000)
        text = re.sub(r" ?\[\d{1,2}\]", "", text)              # source numbers start again for every question
        left -= len(text)
        if left < 0:
            break
        kept.append({"role": m["role"], "content": text})
    while kept and kept[-1]["role"] != "user":                 # never start in the middle of an exchange
        kept.pop()
    return kept[::-1] + turn


def mark_commands(said: str, steps: list[dict]) -> str:
    """Marks the commands that the model made up itself.

    The page has a "put in terminal" button on every command, so a wrong one is dangerous. A command that a tool gave in this
    conversation, word for word, stays as it is. Every other one is marked "unchecked", and the page says so. What the model
    only thought proves nothing.
    """
    seen = "\n".join(
        step["text"] + "".join("\n" + source.get("text", "") for source in step.get("sources", []))
        for step in steps if step["ok"] and step.get("kind") != "thought")

    def was_seen(command: str) -> bool:
        return bool(re.search(rf"(?:^|[\s`]){re.escape(command)}[ \t]*(?:$|`|#)", seen, re.M))

    def check(block: re.Match) -> str:
        lines = [x.strip() for x in block[1].splitlines() if x.strip()]
        if not lines:
            return ""
        commands = [x for x in lines if not x.startswith("#")]
        checked = bool(commands) and all(was_seen(x) for x in commands)
        return f"```{'' if checked else 'unchecked'}\n" + "\n".join(lines) + "\n```"
    # a block that was not closed runs to the end of the text
    return re.sub(r"```[^\n]*\n(.*?)(?:```|\Z)", check, said, flags=re.S)


def only_real_sources(said: str, steps: list[dict]) -> str:
    """Removes source numbers that no tool gave. "[1, 2]" becomes "[1][2]", which is how the page expects them."""
    known = {str(source["n"]) for step in steps for source in step.get("sources", [])}
    said = re.sub(r"\[(\d+(?:, ?\d+)+)\]", lambda m: "".join(f"[{n.strip()}]" for n in m[1].split(",")), said)
    return re.sub(r" ?\[(\d{1,2})\]", lambda m: m[0] if m[1] in known else "", said)


def without_thoughts(said: str) -> str:
    """Some models write their thinking inside the answer."""
    return re.sub(r"<think>.*?(</think>|\Z)", "", said, flags=re.S)
