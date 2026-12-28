"""Pictures in a chat (chat/SPEC.md §26): the tool make_image, and what the model sees of a picture it made. Human-owned (security code).

The tool starts the same job as the Images page (images.py `begin`): the same people, lock, rules, encryption and place. The chat keeps only the
numbers of the pictures. Their texts stay with the pictures, outside the backups, and are gone when a picture is deleted.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
from typing import Any, AsyncIterator

from fastapi import FastAPI
from studio.store import Damaged

from . import context, files, images

NAME = "make_image"
PROFILES = ("general", "uncensored")           # Clear Source only answers from its sources
MOST = 4                                       # pictures in one answer
DONE = "Made. The user sees the picture in the chat, below your text."
GONE = "This picture was deleted."
_NOT = re.compile(r"\b(?:no|not|without|never|instead of|rather than|free of|devoid of|lacks?|lacking)\b(?:\s+[\w-]+){0,3}", re.I)
AGAIN = ("Not sent yet. The image model draws every thing you name, so it would draw what \"{found}\" names. Call make_image again now with another text: don't name the "
         "unwanted thing, and describe what the eye sees in its place: the colour and shape of the whole, what is bare, and how the new parts are attached. "
         "Write no other text, only the call.")
REFUSED = "Not made: {why} This is a fixed rule. Tell the user so in one sentence. Don't try it with other words, and don't suggest how to get around it."


def allowed(app: FastAPI, username: str, rights: list[str], profile: str) -> bool:
    return profile in PROFILES and images.allowed(app.state.settings, username, rights) and app.state.db.lock_info(username)["on"]


def _models(presets: dict[str, Any]) -> dict[str, Any]:
    return {k: m for k, m in presets["models"].items() if m.get("kind") != "video"}


def spec(presets: dict[str, Any]) -> dict[str, Any]:
    models = _models(presets)
    return {"type": "function", "function": {
        "name": NAME,
        "description": "Make a picture, or change one that is in this chat, with the image model on the user's own PC; it appears in the chat. Only when the user asks for a picture or a change. "
                       "Never for a question about a picture: you see the pictures yourself, so answer in words.",
        "parameters": {"type": "object", "properties": {
            "prompt": {"type": "string", "description": "in English, for the image model: what is in the picture, or with `edit` what to change"},
            "edit": {"type": "integer", "minimum": 1, "description": "only to change a picture of this chat: its number, as it stands before the picture (\"Picture 2:\" is 2)"},
            "shape": {"type": "string", "enum": list(presets["sizes"]), "description": f"default {next(iter(presets['sizes']))}"},
            "count": {"type": "integer", "minimum": 1, "maximum": min(MOST, presets["limits"]["max_images"]), "description": "how many versions; 1 unless the user asks for more"},
            "model": {"type": "string", "enum": list(models), "description": f"default {next(iter(models))}; another one only when the user asks for it or for what it is good at"}},
            "required": ["prompt"]}}}


def hint(presets: dict[str, Any]) -> str:
    """What the chat model has to know about the image models."""
    return (
        "\n\nYou can make pictures with the tool make_image; an image model on the user's PC draws them. Use it only when the user asks for a picture or for a change to one. What is on a picture, whether it fits, what something "
        "is: you see the pictures of this chat yourself, so answer that in words, without the tool.\nTo make one: first write one short sentence about what you are "
        "going to make, then call the tool. The image model knows nothing of this chat, so put everything that must be seen in the prompt:\n"
        "- Plain English sentences, about 40 to 120 words: the subject first and exactly, then what is around it, the light, the colours, the angle, and the kind of picture. "
        "That is a photo, unless the user asks for a painting, a drawing or something else.\n"
        "- It draws everything you name, also after \"no\", \"without\" or \"instead of\", and it falls back on how things usually look. So for something unusual never name "
        "what must not be there, and describe what the eye sees: the colour and shape of the whole, and how the parts are attached. For a bird with flowers instead of feathers: "
        "\"A bird whose whole body is a dense bouquet. Hundreds of small pink blossoms are packed tightly from its head to its tail, so the bird is entirely pink; between them its "
        "bare skin shows.\"\n"
        "- Never name a camera or a lens: it gets drawn. Text that must be in the picture goes between quotes, a few words at most.\n"
        "- Keep to what the user asked. Fill in only what they left open.\n"
        "- To change a picture that is already in this chat, give its number as `edit`. Then the prompt says only what changes and what stays: \"Give the man a red woollen hat. Keep his face, "
        "the pose, the light and the background the same.\" The shape stays as it was. Without `edit` the image model sees none of the pictures here, so it can't keep a person or a place.\n"
        "Your turn ends when the picture is there, and from the next message on you can see it. Asked whether it fits, look closely and be honest: name what is right and "
        "what is wrong. For another try, change the words that caused what went wrong, instead of sending the same text again.\n"
        "The image models: " + " ".join(f"{k}: {m.get('about', m['label'])}" for k, m in _models(presets).items()))


def cards(app: FastAPI, username: str, ids: list[int]) -> list[dict[str, Any]]:
    """What the page needs to show these pictures; one that was deleted is only `gone`."""
    rows, models = app.state.db.get_images(ids, username), app.state.image_presets["models"]
    return [{"id": i, "prompt": rows[i]["prompt"], "width": rows[i]["settings"]["width"], "height": rows[i]["settings"]["height"],
             "by": models.get(rows[i]["settings"]["model"], {}).get("label", "")} if i in rows else {"id": i, "gone": True} for i in ids]


def show(app: FastAPI, username: str, rights: list[str], messages: list[dict[str, Any]]) -> None:
    """The messages of a chat, for the page: `pictures` instead of `drawn`."""
    ids = [i for m in messages for i in m.get("drawn") or []]
    if ids and images.allowed(app.state.settings, username, rights):
        found = {c["id"]: c for c in cards(app, username, ids)}
    else:
        found = {i: {"id": i, "gone": True} for i in ids}
    for m in messages:
        m["pictures"] = [found[i] for i in m.pop("drawn", None) or []]


class Drawer:
    """The tool for one answer."""

    def __init__(self, app: FastAPI, username: str, chat: dict[str, Any], stop: asyncio.Event | None = None) -> None:
        self.app, self.username, self.chat, self.stop = app, username, chat, stop
        self.presets = app.state.image_presets
        self.spec, self.hint = spec(self.presets), hint(self.presets)
        self.made: list[int] = []
        self.asked_again = False
        self.refused = False                   # by a rule: then no other words in this answer either

    # ---------------------------------------------------------------- what the model sees of earlier ones
    def look(self, image_id: int) -> bytes | None:
        """A picture as a JPEG for the model, or None when it is gone."""
        row = self.app.state.db.get_image(image_id, self.username)
        try:
            return files.picture(self.app.state.image_store.open(self.username, row["file"], row["key"], "image"))[0] if row else None
        except (Damaged, files.FileError, OSError):
            return None

    def as_said(self, m: dict[str, Any]) -> list[dict[str, Any]]:
        """An answer with pictures, as the model gave it: its text with the call, and what came back."""
        rows = self.app.state.db.get_images(m["drawn"], self.username)
        first = next(iter(rows.values()), None)
        args = {"prompt": first["prompt"], "shape": first["settings"]["size"], "model": first["settings"]["model"], **({"count": len(m["drawn"])} if len(m["drawn"]) > 1 else {}),
                **({"edit": first["settings"]["from"]} if first["settings"].get("from") else {})} \
            if first else {"prompt": ""}
        call = f"image_{m['id']}"
        return [{"role": "assistant", "content": m["content"], "tool_calls": [{"id": call, "type": "function", "function": {
                    "name": NAME, "arguments": json.dumps(args, ensure_ascii=False)}}]},
                {"role": "tool", "tool_call_id": call, "content": DONE if first else GONE}]

    def _to_change(self, which: int) -> bytes | None:
        """The picture of this chat with this number (context.pictures_of), or None."""
        db = self.app.state.db
        there = context.pictures_of(db.get_messages(self.chat["id"], self.username))
        if not 1 <= which <= len(there):
            return None
        kind, i = there[which - 1]
        try:
            if kind == "file":
                return bytes(db.get_file_content(i) or b"") or None
            row = db.get_image(i, self.username)
            return self.app.state.image_store.open(self.username, row["file"], row["key"], "image") if row else None
        except (Damaged, OSError):
            return None

    def _said(self) -> dict[str, Any]:
        """What the rules need to know of this chat: every text in it with those of its pictures, and whether a photo was sent."""
        msgs = self.app.state.db.get_messages(self.chat["id"], self.username)
        rows = self.app.state.db.get_images([i for m in msgs for i in m["drawn"]], self.username)
        newest = next((m["content"] for m in reversed(msgs) if m["role"] == "user"), "")
        return {"chat": [*(m["content"] for m in msgs), *(r["prompt"] for r in rows.values()), newest],
                "chat_photo": any(f["kind"] == "image" for m in msgs for f in m["files"])}

    # ---------------------------------------------------------------- the tool
    async def run(self, arguments: str) -> AsyncIterator[tuple[str, Any]]:
        """("start", {...}) when a job begins, ("refused", why) when a rule says no, and always last ("result", the text for the model)."""
        try:
            args = json.loads(arguments or "{}")
            form = {"prompt": args["prompt"], "size": args.get("shape"), "model": args.get("model"), "count": int(args.get("count") or 1)}
            edit = int(args.get("edit") or 0)
            if not isinstance(form["prompt"], str) or form["model"] is not None and form["model"] not in _models(self.presets):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            yield "result", "Error: the arguments were not right. Give a prompt, and only the shapes and models of the tool."
            return
        if self.refused or len(self.made) + form["count"] > MOST:
            yield "result", REFUSED.format(why="a rule refused it already.") if self.refused else f"Error: at most {MOST} pictures in one answer."
            return
        said = self._said()
        if edit:
            photo = self._to_change(edit)
            if photo is None:
                yield "result", "Error: there is no picture with that number in this chat."
                return
            form["photo"] = base64.b64encode(photo).decode()
            form["size"] = None                # it keeps its own shape
            if not self.presets["models"].get(form["model"] or "", {}).get("edit"):
                form["model"] = None           # the first one that can
            said["from"] = edit
            said["chat_photo"] = True          # what the user asked counts for the rule about photos too, also for a picture that was made here
        elif not self.asked_again and (found := _NOT.search(re.sub(r'"[^"]*"', "", form["prompt"]))):          # once: the chat model is still loaded, so this costs seconds
            self.asked_again = True
            yield "result", AGAIN.format(found=found.group())
            return
        try:
            job = await self.app.state.begin_image(self.username, form, said)
        except images.No as e:
            self.refused = e.rule
            if e.rule:
                yield "refused", str(e)
            yield "result", REFUSED.format(why=str(e)) if e.rule else f"Not made: {e} Tell the user."
            return
        yield "start", {"count": form["count"], **({"edit": True} if edit else {})}
        stopping = asyncio.ensure_future(self.stop.wait()) if self.stop else None
        try:
            await asyncio.wait({job.task, stopping} if stopping else {job.task}, return_when=asyncio.FIRST_COMPLETED)
        finally:                               # Stop in the chat, or the answer itself ended: then the job too
            if stopping:
                stopping.cancel()
            if not job.task.done():
                job.task.cancel()
                await asyncio.wait({job.task})
            self.made += job.state["made"]
        yield "result", DONE if job.state["made"] else f"Not made: {job.state['error']} Tell the user."
