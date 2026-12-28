"""What the model sees of a chat, how full the context is, and compression (chat/SPEC.md §6).

Fill in the functions marked TODO. Tests: chat/tests/test_step_context.py
`db` is coder.db.DB; `chat` is the dict from db.get_chat(chat_id, username) (keys: id, username,
title, profile, last_prompt_tokens, last_completion_tokens, ...).
"""
from __future__ import annotations

import base64
import io
import math
import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from studio import rules

from PIL import Image

from . import files

# TODO (task R02): append to the "general" prompt, after "Use Markdown.", exactly this sentence (SPEC §11.4):
#   " When you write a complete file, put its file name after the language on the opening fence line,
#    for example ```html index.html"
SYSTEM_PROMPTS = {
    "general": ("You are Dewdrop, a helpful assistant running locally on Cédric's PC. "
                "Answer in the user's language. Use Markdown. Write formulas and sums in plain text (for example "
                "A = πr² or 17 × 23 = 391), never in LaTeX or between $ signs: they are not rendered. Never wrap a "
                "normal answer or a story in a code block."
                " When you write a complete file, put its file name after the language on the opening fence line, for example ```html index.html"),
    "evidence": ("You are Clear Source. Answer only from medical evidence and say when the evidence is "
                 "weak or missing. Answer in the user's language. Use Markdown. "
                 "Research before you answer: search PubMed with English medical terms, and search again with other "
                 "terms when the first results are few or off-topic; use the profile's websites for Dutch advice and "
                 "guidelines; open a page when a snippet is not enough. Then answer: start with the short answer, "
                 "quote the key finding of the most important sources as a Markdown quote (> \"...\" [n]), and end "
                 "with how strong the evidence is (for example: several large reviews agree, or only small studies)."),
}
SYSTEM_PROMPTS["uncensored"] = SYSTEM_PROMPTS["general"]    # another model, the same instructions (SPEC §19)
SUMMARY_PREFIX = "Summary of the earlier conversation: "
SUMMARISE_PROMPT = ("Write notes of this conversation so far, so that you can continue it as if you still had all of it. Keep: who and "
                    "what it is about, names, numbers, dates and links, what the user wants and prefers, what was decided and why, what "
                    "was made or found, the tone and running story if there is one, and what is still open. Keep everything from an "
                    "earlier summary that still matters. At most 600 words, in the language of the conversation. Only what was "
                    "really said; write nothing but the notes.")
KEEP = 4                      # at least so many messages are kept word for word after a compression ...
KEEP_PART = 0.6               # ... and as many more of the newest as fit in this part of the conversation's length

WEB_SIDE, WEB_TOKENS = 512, 250   # a picture from the web goes to the model smaller
PICTURE_TOKENS = 1500         # about what one picture takes, for the estimate before the model has counted

_cache: dict[str, tuple[float, int]] = {}    # STATUS_URL -> (time fetched, n_ctx)


def ctx_max(settings: Any, now: Callable[[], float] = time.monotonic) -> int:
    """The model's context size in tokens.

    TODO (task S05).
      - settings.STATUS_URL empty -> settings.CTX_DEFAULT
      - cached value for this STATUS_URL younger than 300 s (by now()) -> return it
      - else httpx.get(STATUS_URL.rstrip("/") + "/api/status", timeout=5).json()["gateway"]["n_ctx"];
        if it is a positive int, cache (now(), value) and return it
      - any exception or bad value -> settings.CTX_DEFAULT (don't cache)
    """
    if not settings.STATUS_URL:
        return settings.CTX_DEFAULT
    cached = _cache.get(settings.STATUS_URL)
    if cached and now() - cached[0] < 300:
        return cached[1]
    try:
        import httpx

        from . import inside
        resp = httpx.get(settings.STATUS_URL.rstrip("/") + "/api/status", timeout=5, verify=inside.verify(settings))
        n_ctx = resp.json()["gateway"]["n_ctx"]
        if isinstance(n_ctx, int) and n_ctx > 0:
            _cache[settings.STATUS_URL] = (now(), n_ctx)
            return n_ctx
    except Exception:
        pass
    return settings.CTX_DEFAULT


def window(settings: Any) -> dict:
    """TODO (task S05). {"max": m, "compress_at": (m * 3) // 4} with m = ctx_max(settings)."""
    m = ctx_max(settings)
    return {"max": m, "compress_at": (m * 3) // 4}


def text_of(content: Any) -> str:
    """The text of a message as it goes to the model; with pictures its content is a list of parts."""
    return content if isinstance(content, str) else "".join(p.get("text", "") for p in content)


def picture_part(data: bytes) -> dict:
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode()}}


def small(data: bytes) -> bytes:
    """A web picture as the model gets it: about 200 tokens, enough to say what is on it."""
    im, out = files.open_picture(data), io.BytesIO()
    im.thumbnail((WEB_SIDE, WEB_SIDE), Image.Resampling.LANCZOS)
    im.save(out, "JPEG", quality=85)
    return out.getvalue()


def pictures_of(msgs: list[dict]) -> list[tuple[str, int]]:
    """Every picture of a chat in order: sent or from the web ("file"), or made ("drawn"). Number 1 is the first; deleted ones keep their number, so a number never changes."""
    return [x for m in msgs if m["role"] in ("user", "assistant") for x in [*(("file", f["id"]) for f in m.get("files") or [] if f["kind"] == "image"),
                                                                            *(("drawn", i) for i in (m.get("drawn") or [] if m["role"] == "assistant" else []))]]


def with_pictures(db: Any, msgs: list[dict], look: Callable[[int], bytes | None] | None = None, numbers: dict[tuple[str, int], int] | None = None) -> dict[int, list[dict]]:
    """The newest PICTURES_MOST pictures of these messages (SPEC §16.7), as parts for the model: message id -> parts.
    `look` opens a picture the model made itself (SPEC §26). It goes with the message after it: the model's own messages hold only text.
    So do pictures from the web (SPEC §27), small, and counted apart: a search never pushes a photo of the user out of sight.
    With `numbers` each picture has its number in front, so the model can say which one to change."""
    def named(kind: str, i: int, data: bytes) -> list[dict]:
        return [*([{"type": "text", "text": f"Picture {numbers[kind, i]}:"}] if numbers else []), picture_part(data)]

    out: dict[int, list[dict]] = {}
    left, web = files.PICTURES_MOST, files.PICTURES_MOST
    after = None                                                     # the next message of the user
    for m in reversed(msgs):
        if m["role"] == "assistant" and look and after is not None:
            for i in reversed(m.get("drawn") or []):
                data = look(i) if left else None
                if data:
                    out[after] = [*named("drawn", i, data), *out.get(after, [])]
                    left -= 1
        if m["role"] == "assistant" and after is not None and web:
            for i in reversed([f["id"] for f in m.get("files") or [] if f["kind"] == "image"][-web:]):
                data = db.get_file_content(i)
                if data:
                    out[after] = [*named("file", i, small(bytes(data))), *out.get(after, [])]
                    web -= 1
        after = m.get("id") if m["role"] == "user" else after
        ids = [f["id"] for f in m.get("files") or [] if f["kind"] == "image"] if m["role"] == "user" and left else []
        for fid in ids[-left:] if ids else []:
            data = db.get_file_content(fid)
            if data:
                out.setdefault(m["id"], []).extend(named("file", fid, bytes(data)))
                left -= 1
    return out


def context_messages(db: Any, chat: dict, pictures: bool = True, drawer: Any = None) -> list[dict]:
    """The chat's history as sent to the model, after the latest summary.

    TODO (task S06). Steps:
      1. msgs = db.get_messages(chat["id"], chat["username"])   (ordered oldest first)
      2. find the index of the LAST message with role "summary" (none -> -1)
      3. out = []; if found: out.append({"role": "system", "content": SUMMARY_PREFIX + that content})
      4. append {"role": m["role"], "content": m["content"]} for every user/assistant message after it
    """
    from . import webpics                        # it uses this file too
    msgs = db.get_messages(chat["id"], chat["username"])
    last_summary_idx = -1
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i]["role"] == "summary":
            last_summary_idx = i
            break
    out = []
    if last_summary_idx >= 0:
        out.append({"role": "system", "content": SUMMARY_PREFIX + msgs[last_summary_idx]["content"]})
    rest = [m for m in msgs[last_summary_idx + 1:] if m["role"] in ("user", "assistant")]
    numbers = {x: n for n, x in enumerate(pictures_of(msgs), 1)} if drawer else None
    parts = with_pictures(db, rest, drawer.look if drawer else None, numbers) if pictures else {}
    for m in rest:
        seen = parts.get(m.get("id"))
        if m["role"] == "assistant" and webpics.ids_of(m):
            out.extend(webpics.as_said(db, chat["username"], m))
        if m["role"] == "assistant" and m.get("drawn"):
            # the call as it was made: a model that only reads "I made a picture" says that the next time too, without making one
            out.extend(drawer.as_said(m) if drawer else [{"role": "assistant", "content": (m["content"] + " (A picture was made here.)").strip()}])
            continue
        out.append({"role": m["role"], "content": [*seen, {"type": "text", "text": m["content"]}] if seen else m["content"]})
    return out


# TODO (task B11): build_messages uses the profile's own system prompt (SPEC §12.2):
#   from . import profiles   (inside the function: profiles imports context)
#   cfg = profiles.config(db, chat["username"], chat["profile"])
#   return [{"role": "system", "content": profiles.system_prompt(cfg)}] + context_messages(db, chat)
def build_messages(db: Any, chat: dict, pictures: bool = True, drawer: Any = None) -> list[dict]:
    from . import profiles
    cfg = profiles.config(db, chat["username"], chat["profile"])
    return [{"role": "system", "content": profiles.system_prompt(cfg)}] + context_messages(db, chat, pictures, drawer)


def pictures_seen(db: Any, chat: dict) -> tuple[int, int]:
    """How many pictures of this chat the model sees with the next message: (sent or made, from the web)."""
    n = web = 0
    for m in reversed(db.get_messages(chat["id"], chat["username"])):
        if m["role"] == "summary":
            break
        here = sum(f["kind"] == "image" for f in m.get("files") or [])
        n, web = (n + here, web) if m["role"] == "user" else (n + len(m.get("drawn") or []), web + here)
    return min(n, files.PICTURES_MOST), min(web, files.PICTURES_MOST)


def no_pictures(chat: dict, new: int, text: str, db: Any) -> str | None:
    """Why this message can't go with its pictures (SPEC §16.7), or None. `new` = how many are attached to it."""
    if new > files.PICTURES_MOST:
        return f"At most {files.PICTURES_MOST} pictures in one message."
    if new and chat["profile"] == "evidence":
        return "Clear Source can't look at pictures. Start a General chat for that."
    if chat["profile"] == "uncensored" and (new or any(pictures_seen(db, chat))) and rules.no_sexual_images_of_children({"prompt": text}):
        return "Dewdrop never talks about anybody under 18 in a sexual way with a picture, and this text could mean that."
    return None


def used(db: Any, chat: dict) -> int:
    """Tokens in use.

    TODO (task S07). If chat["last_prompt_tokens"] is not None: last_prompt_tokens +
    (last_completion_tokens or 0). Else math.ceil(total characters of every "content" in
    build_messages(db, chat) / 4).
    """
    if chat["last_prompt_tokens"] is not None:
        return chat["last_prompt_tokens"] + (chat["last_completion_tokens"] or 0)
    total_chars = sum(len(m["content"]) for m in build_messages(db, chat, pictures=False))
    own, web = pictures_seen(db, chat)
    return math.ceil(total_chars / 4) + PICTURE_TOKENS * own + WEB_TOKENS * web


def info(db: Any, chat: dict, settings: Any) -> dict:
    """TODO (task S07). {"used": used(db, chat), "max": ..., "compress_at": ...} (merge window(settings))."""
    w = window(settings)
    return {"used": used(db, chat), "max": w["max"], "compress_at": w["compress_at"]}


def just_before(iso: str) -> str:
    """TODO (task S08). The ISO-8601 time one microsecond before `iso`, same format.
    datetime.fromisoformat(iso) - timedelta(microseconds=1), then .isoformat()."""
    dt = datetime.fromisoformat(iso) - timedelta(microseconds=1)
    return dt.isoformat()


def keep_count(messages: list[dict]) -> int:
    """How many of the newest messages stay word for word."""
    room, n = sum(len(m["content"]) for m in messages) * KEEP_PART, 0
    for m in reversed(messages):
        room -= len(m["content"])
        if room < 0:
            break
        n += 1
    return max(KEEP, n)


async def compress(db: Any, chat: dict, settings: Any,
                   complete: Callable[[Any, list[dict]], Awaitable[str]]) -> bool:
    """Summarise the oldest messages after the latest summary, all but the last keep_count(). True if it did.

    TODO (task S08). Steps:
      1. msgs = db.get_messages(chat["id"], chat["username"]); take the user/assistant messages
         after the last "summary" message (same rule as context_messages)
      2. if len(those) <= KEEP: return False
      3. old, kept = those[:-KEEP], those[-KEEP:]
      4. transcript = "\n\n".join(f"{m['role']}: {m['content']}" for m in old)
         (if there was an earlier summary, put "Earlier summary: <it>\n\n" in front)
      5. text = await complete(settings, [{"role": "system", "content": SUMMARISE_PROMPT},
                                          {"role": "user", "content": transcript}])
      6. db.add_message_at(chat["id"], "summary", text, just_before(kept[0]["created"]))
      7. db.reset_chat_usage(chat["id"])   (so used() estimates again)
      8. return True
    """
    msgs = db.get_messages(chat["id"], chat["username"])
    last_summary_idx = -1
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i]["role"] == "summary":
            last_summary_idx = i
            break
    those = [m for m in msgs[last_summary_idx + 1:] if m["role"] in ("user", "assistant")]
    if len(those) <= KEEP:
        return False
    n = keep_count(those)
    old, kept = those[:-n], those[-n:]
    parts = []
    if last_summary_idx >= 0:
        parts.append(f"Earlier summary: {msgs[last_summary_idx]['content']}")
    parts.append("\n\n".join(f"{m['role']}: {m['content']}" for m in old))
    transcript = "\n\n".join(parts)
    text = await complete(settings, [{"role": "system", "content": SUMMARISE_PROMPT},
                                     {"role": "user", "content": transcript}])
    db.add_message_at(chat["id"], "summary", text, just_before(kept[0]["created"]))
    db.reset_chat_usage(chat["id"])
    return True


def _unused() -> None:  # imports you will need
    math.ceil(1.0)
    datetime.now() - timedelta(0)
