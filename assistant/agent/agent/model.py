"""Talks to the language model: llama.cpp's server, which speaks the same language as OpenAI's API."""
from __future__ import annotations

import json
import logging
from collections.abc import Callable

import httpx

log = logging.getLogger("uvicorn.error")
THINKING_TOKENS = 700         # how much it may think before each step


class ModelError(Exception):
    """Something the assistant cannot work without does not answer. The text is for the owner."""


class TooLong(Exception):
    """The conversation does not fit in the model's memory."""


class Model:
    """The model server."""

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=url, timeout=httpx.Timeout(180, connect=5), transport=transport)

    def ready(self) -> bool:
        """True when the model is loaded and can answer."""
        try:
            return self.http.get("/health", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def ask(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None], on_thought: Callable[[str], None],
            stopped: Callable[[], bool], thinking: bool = True, **more: object) -> tuple[str, list[dict]]:
        """One answer of the model: the text, and the tools it wants to use as [{"id", "name", "arguments" (JSON text)}].

        The answer comes in small pieces. on_text and on_thought get everything so far after each piece, so that a page can show
        it growing. stopped is asked after each piece; when it says True we stop listening, and that stops the model too.
        more: other settings for the model, such as max_tokens.
        """
        body = {
            "messages": messages, "tools": tools, "stream": True, "temperature": 0.2, "max_tokens": 1900,
            "cache_prompt": True,         # keep what it has read, so the next step starts faster
            "thinking_budget_tokens": THINKING_TOKENS, "chat_template_kwargs": {"enable_thinking": thinking}, **more,
        }
        text, thought, calls = "", "", {}
        try:
            with self.http.stream("POST", "/v1/chat/completions", json=body) as response:
                if response.status_code != 200:
                    self._explain(response)
                for line in response.iter_lines():
                    if stopped():
                        break
                    if not line.startswith("data:") or line.strip() == "data: [DONE]":
                        continue
                    choices = json.loads(line[5:]).get("choices") or [{}]
                    piece = choices[0].get("delta") or {}
                    if piece.get("reasoning_content"):
                        thought += piece["reasoning_content"]
                        on_thought(thought)
                    if piece.get("content"):
                        text += piece["content"]
                        on_text(text)
                    for part in piece.get("tool_calls") or []:
                        self._add_call(calls, part)
        except (httpx.HTTPError, ValueError) as e:
            log.error("model: %s", type(e).__name__)
            raise ModelError("the model does not answer; it may be off or still starting") from e
        return text, [calls[n] for n in sorted(calls)]

    @staticmethod
    def _explain(response: httpx.Response) -> None:
        """Always raises: the error of the server in words the owner understands."""
        problem = response.read().decode(errors="replace")
        if response.status_code == 400 and "context" in problem:
            raise TooLong
        if response.status_code == 503:
            raise ModelError("the model is starting, try again in a minute")
        raise ModelError(f"the model gave an error ({response.status_code})")

    @staticmethod
    def _add_call(calls: dict[int, dict], part: dict) -> None:
        """A tool call comes in pieces as well: first the name, then its arguments bit by bit."""
        call = calls.setdefault(part.get("index", 0), {"id": "", "name": "", "arguments": ""})
        function = part.get("function") or {}
        call["id"] = part.get("id") or call["id"]
        call["name"] = function.get("name") or call["name"]
        call["arguments"] += function.get("arguments") or ""
