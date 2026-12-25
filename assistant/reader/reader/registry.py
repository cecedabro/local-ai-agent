"""The fixed list of tools. The model picks a name and values; this file decides if they are allowed."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ToolError(Exception):
    """A message the model and the owner may read."""


@dataclass(frozen=True)
class Found:
    """A result with sources the assistant can name: [{"title", "url", "text"}]."""

    text: str
    sources: list[dict]


@dataclass(frozen=True)
class Tool:
    """One tool. params describes the arguments the way the model's API wants them; run is the function behind it."""

    name: str
    description: str
    params: dict[str, dict]
    required: tuple[str, ...]
    run: Callable[..., "str | Found"]

    def schema(self) -> dict:
        """The tool as the model gets it."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.params,
                    "required": list(self.required),
                    "additionalProperties": False,
                },
            },
        }


def text(about: str) -> dict:
    """A text argument of a tool. The description is for the model."""
    return {"type": "string", "description": about}


def number(about: str, low: int, high: int) -> dict:
    """A whole number as argument of a tool. check() moves a value outside low..high to the nearest allowed one."""
    return {"type": "integer", "description": about, "minimum": low, "maximum": high}


# What a secret looks like in a log or a file -> what is shown instead.
SECRETS = [
    (re.compile(r"(?i)\b(bearer|basic)\s+[a-z0-9._~+/=-]{8,}"), r"\1 [hidden]"),
    (
        re.compile(
            r"(?i)([\"']?[\w-]*(?:api[_-]?key|token|passw(?:or)?d|secret|passkey|authorization)[\"']?\s*[=:]\s*[\"']?)"
            r"(?!\[hidden|bearer\b|basic\b)[^\s\"'&,;]{4,}"
        ),
        r"\1[hidden]",
    ),
    (re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)"), "[hidden]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[hidden key]"),
]


def clean(text: str, limit: int = 6000) -> str:
    """Text from logs, torrents and files: no control characters, no obvious secrets, not longer than the model can hold."""
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text)
    text = "".join(c for c in text if c in "\n\t" or (c.isprintable()))
    for pattern, new in SECRETS:
        text = pattern.sub(new, text)
    return text if len(text) <= limit else text[:limit] + "\n[cut off: too long]"


def check(tool: Tool, args: Any) -> dict:
    """Only known names, right types, and values from the list. Raises ToolError."""
    if not isinstance(args, dict):
        raise ToolError("the arguments must be an object")
    if unknown := sorted(set(args) - set(tool.params)):
        raise ToolError(f"unknown argument: {', '.join(map(str, unknown))[:80]}")
    if missing := [n for n in tool.required if args.get(n) in (None, "")]:
        raise ToolError(f"missing argument: {', '.join(missing)}")
    out = {}
    for name, value in args.items():
        spec = tool.params[name]
        if value is None:
            continue
        if spec["type"] == "integer":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value != int(value):
                raise ToolError(f"{name} must be a whole number")
            value = max(spec["minimum"], min(int(value), spec["maximum"]))
        elif not isinstance(value, str) or len(value) > 200:
            raise ToolError(f"{name} must be a short text")
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError(f"{name} must be one of: {', '.join(spec['enum'])}")
        out[name] = value
    return out
