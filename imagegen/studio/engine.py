"""From what somebody chose on the page to a job for the image engine, and back to PNG files. Human-owned.

presets.toml says what can be chosen. The gateway (status/app.py, SPEC §19) takes only these fields and passes the job on to the PC."""
from __future__ import annotations

import base64
import binascii
import json
import secrets
import tomllib
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

PRESETS = Path(__file__).with_name("presets.toml")
PROMPT_MAX = 4000
PNG = b"\x89PNG\r\n\x1a\n"
PARTS = ("shift", "sigmas")          # what only some video models have


class Wrong(ValueError):
    """Something on the form is not right. The text is for the person."""


class Failed(Exception):
    """The engine could not do it. The text is for the person."""


def presets(path: Path = PRESETS) -> dict[str, Any]:
    p = tomllib.loads(path.read_text())
    for name, style in p["styles"].items():
        if "{prompt}" not in style["text"] or style.get("model", next(iter(p["models"]))) not in p["models"]:
            raise ValueError(f"style {name} in presets.toml needs {{prompt}} in its text, and a model that exists")
    return p


def _sizes(table: dict[str, list[int]]) -> list[dict[str, Any]]:
    return [{"id": k, "width": w, "height": h} for k, (w, h) in table.items()]


def options(p: dict[str, Any]) -> dict[str, Any]:
    """What the page needs to draw its form."""
    return {"models": [{"id": k, "label": m["label"], "about": m.get("about", ""), "steps": m["steps"], "cfg": m["cfg"], "edit": m.get("edit", False),
                        "video": m.get("kind") == "video", "seconds": m.get("seconds", []), "sizes": _sizes(m.get("sizes", {}))} for k, m in p["models"].items()],
            "styles": [{"id": k, "label": s["label"], "text": s["text"], "model": s.get("model")} for k, s in p["styles"].items()],
            "sizes": _sizes(p["sizes"]), "limits": p["limits"], "prompt_max": PROMPT_MAX}


def shape(width: int, height: int) -> tuple[int, int]:
    """The size of an edited photo: the shape of the photo, about 1 megapixel, sides a multiple of 16."""
    if max(width, height) > 4 * min(width, height):
        raise Wrong("This photo is too long and narrow. Crop it first.")
    scale = (1024 * 1024 / (width * height)) ** 0.5
    return tuple(max(256, min(2048, round(x * scale / 16) * 16)) for x in (width, height))  # type: ignore[return-value]


def job(p: dict[str, Any], form: dict[str, Any], photo: tuple[int, int] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the job for the gateway, the settings to remember with the image). form: prompt, and what differs from the defaults of
    model, style, size, count, seed, steps and cfg; for a video also seconds. Without a seed a random one is picked, so every image can be made again.
    photo: the width and height of the picture that is edited; the caller adds the picture itself to the job."""
    def whole(key: str, default: int, low: int, high: int) -> int:
        v = form.get(key)
        if v is None:
            return default
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise Wrong(f"{key} must be a whole number from {low} to {high}.")
        return v

    def one_of(key: str, table: dict[str, Any], default: str) -> str:
        v = form.get(key) or default
        if not isinstance(v, str) or v not in table:
            raise Wrong(f"This {key} does not exist.")
        return v

    prompt = form.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise Wrong("Describe it first.")
    prompt = prompt.strip()
    if len(prompt) > PROMPT_MAX:
        raise Wrong(f"The text can be at most {PROMPT_MAX} characters.")
    style = one_of("style", p["styles"], next(iter(p["styles"])))
    model = one_of("model", p["models"], p["styles"][style].get("model") or next(k for k, m in p["models"].items() if m.get("edit") or not photo))
    if photo and not p["models"][model].get("edit"):
        raise Wrong(f"{p['models'][model]['label']} can't edit photos. Choose a FLUX model.")
    if p["styles"][style].get("model", model) != model:
        raise Wrong("This style works only with its own model.")
    m = p["models"][model]
    video, sizes = m.get("kind") == "video", m.get("sizes", p["sizes"])
    size = one_of("size", sizes, next(iter(sizes)))
    width, height = shape(*photo) if photo else sizes[size]
    cfg = form.get("cfg", m["cfg"])
    if isinstance(cfg, bool) or not isinstance(cfg, (int, float)) or not 0 <= cfg <= 20:
        raise Wrong("cfg must be a number from 0 to 20.")
    settings = {"model": model, "style": style, "size": size, "width": width, "height": height, "steps": whole("steps", m["steps"], 1, p["limits"]["max_steps"]),
                "cfg": cfg, "seed": whole("seed", secrets.randbelow(2**31 - 8), 0, 2**31 - 8), **({"edited": True} if photo else {})}
    if video:
        seconds = form.get("seconds", m["seconds"][-1])
        if isinstance(seconds, bool) or seconds not in m["seconds"]:
            raise Wrong(f"This model makes videos of {' or '.join(map(str, m['seconds']))} seconds.")
        settings.update(video=True, seconds=seconds, fps=m["fps"])
    out = {"prompt": p["styles"][style]["text"].replace("{prompt}", prompt.rstrip(".")), "width": width, "height": height, "seed": settings["seed"],
           "count": 1 if video else whole("count", 1, 1, p["limits"]["max_images"]), "steps": settings["steps"], "cfg": cfg,
           "model": {"recipe": m["recipe"], "files": m["files"]}, "loras": [*m.get("loras", []), *p["styles"][style].get("loras", [])]}
    if video:                                                # the engine wants a multiple of `step` frames, and one
        out.update(frames=settings["seconds"] * m["fps"] // m["step"] * m["step"] + 1, fps=m["fps"], **{k: m[k] for k in PARTS if k in m})
        del out["count"]
        if m.get("rounds") == 2:
            out["high_steps"] = settings["steps"]
        if settings["steps"] != m["steps"]:                  # the fixed noise levels belong to the model's own number of steps
            out.pop("sigmas", None)
    out.update({k: m[k] for k in ("sampler", "scheduler") if k in m})
    return out, settings


def takes(presets: dict[str, Any], remember: dict[str, Any], job: dict[str, Any]) -> dict[str, float]:
    """Seconds for the parts of this job, from presets.toml: more pixels and more frames take longer."""
    m = presets["models"][remember["model"]]
    w, h = next(iter(m.get("sizes", presets["sizes"]).values()))
    full = w * h * (m["seconds"][-1] * m["fps"] if "frames" in job else 1)
    size = job["width"] * job["height"] * job.get("frames", 1) / full
    return {"text": m["takes"]["text"], "step": m["takes"]["step"] * size, "decode": m["takes"]["decode"] * size * job.get("count", 1)}


async def draw(url: str, key: str, body: dict[str, Any], transport: httpx.AsyncBaseTransport | None = None, verify: Any = True) -> AsyncIterator[dict[str, Any]]:
    """{"stage", "at", "of", "pass", "pc"} while it draws, then {"png": bytes, "n": which} per image, or {"mp4": bytes, "n": 0}. Failed says why it stopped. Leaving the loop, or
    cancelling the task, closes the connection; the gateway then stops the engine."""
    path = "/videos" if "frames" in body else "/images"
    wait = httpx.Timeout(10, read=2800 if "frames" in body else 960)      # nothing comes back while another answer is being written
    try:
        async with httpx.AsyncClient(timeout=wait, transport=transport, verify=verify) as client:
            async with client.stream("POST", url.rstrip("/") + path, json=body, headers={"Authorization": f"Bearer {key}"}) as r:
                if r.status_code != 200:
                    raise Failed(_reason(await r.aread()))
                done = False
                async for line in r.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = json.loads(line[6:])
                    if event.get("error"):
                        raise Failed(str(event["error"]))
                    if "png" in event:
                        png = base64.b64decode(event["png"], validate=True)
                        if not png.startswith(PNG):
                            raise Failed("The image engine sent something that is not an image.")
                        yield {"png": png, "n": int(event["image"])}
                    elif "mp4" in event:
                        yield {"mp4": base64.b64decode(event["mp4"], validate=True), "n": 0}
                    elif event.get("done"):
                        done = True
                    else:
                        yield {"stage": str(event.get("stage") or ""), "at": event.get("at") or 0, "of": event.get("of") or 0, "pass": event.get("pass") or 0,
                               "pc": event.get("pc") if isinstance(event.get("pc"), dict) else None}
                if not done:
                    raise Failed("The connection to the PC broke off.")
    except (httpx.HTTPError, ValueError, KeyError, binascii.Error):
        raise Failed("The PC can't be reached right now.") from None


def _reason(raw: bytes) -> str:
    try:
        error = json.loads(raw)["error"]
        return str(error["message"] if isinstance(error, dict) else error)[:300]
    except (ValueError, KeyError, TypeError):
        return "The PC can't be reached right now."
