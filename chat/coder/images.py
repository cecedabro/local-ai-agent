"""Images and videos in Dewdrop (chat/SPEC.md §22): the page, the /api/images routes, and the one job per account that runs. Human-owned (security code).

What may be made is in imagegen/studio/rules.py, the models and styles in imagegen/studio/presets.toml. This file joins them to Dewdrop:
the text comes in sealed (Cloudflare can't read it), the rules look at it, the gateway draws it, and the picture is encrypted before it touches
the disk. Only accounts with the passkey lock on can make images. Texts never go in a log.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

import av
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from PIL import Image

from studio import engine, rules
from studio.store import Damaged, Store

from . import files, gateway, inside, vault
from .howfar import HowFar

log = logging.getLogger("dewdrop.images")
RIGHT = "images"                               # given by name; an admin does not have it by itself
LABEL = "image prompt"                         # what the browser seals, as in lock.js `parcel`
THUMB = 512
SEALED_MOST = 10_000_000                       # a form with a photo in it
PAGE = 60
TYPES = {"image": ("image/png", "png"), "video": ("video/mp4", "mp4"), "thumb": ("image/webp", "webp")}
MARK = "Made with AI in Dewdrop"               # in the file itself: LTX-2.5's licence wants a video to say so. Never the text it was made from.


def allowed(settings: Any, username: str, rights: list[str]) -> bool:
    return bool(settings.IMAGES_DIR and settings.VAULT_KEY) and RIGHT in rights and rules.may_use(username, settings.ADMIN_USER)


def for_page(app: FastAPI, username: str, rights: list[str]) -> dict[str, Any] | None:
    """What the page needs for Images, or None for who may not use it."""
    if not allowed(app.state.settings, username, rights):
        return None
    return {"lock_on": app.state.db.lock_info(username)["on"], "options": engine.options(app.state.image_presets)}


class No(Exception):
    """This job can't start; the text is for the person, the status for the page. `rule`: rules.py said no."""

    def __init__(self, why: str, status: int = 422, rule: bool = False) -> None:
        super().__init__(why)
        self.status, self.rule = status, rule


class Drawing:
    """One job. It goes on when the page closes; the page asks how far it is."""

    def __init__(self, count: int, video: bool = False, far: HowFar | None = None) -> None:
        self.state: dict[str, Any] = {"running": True, "stage": "waiting", "count": count, "video": video, "pc": None, "made": [], "error": ""}
        self.task: asyncio.Task | None = None
        self.far = far
        self.like: tuple = ()
        self.began = time.monotonic()
        self.ended: float | None = None

    def now(self) -> dict[str, Any]:
        t = self.ended or time.monotonic()
        return {**self.state, **(self.far.now(t) if self.far else {}), "elapsed_s": round(t - self.began, 1)}

    def heard(self, event: dict[str, Any]) -> None:
        self.state.update(stage=event["stage"], pc=event.get("pc"))
        if self.far:
            self.far.heard(event, time.monotonic())


def is_drawing(app: FastAPI, username: str) -> bool:
    d = app.state.drawings.get(username)
    return bool(d and d.state["running"])


def forget(settings: Any, db: Any, username: str) -> None:
    """The picture files of an account that is about to be deleted."""
    if settings.IMAGES_DIR and Path(settings.IMAGES_DIR).is_dir():
        store = Store(settings.IMAGES_DIR)
        for name in db.image_files(username):
            store.delete(name)


def small(im: Image.Image) -> bytes:
    im = im.convert("RGB")
    im.thumbnail((THUMB, THUMB))
    out = io.BytesIO()
    im.save(out, "WEBP", quality=82)
    return out.getvalue()


def thumbnail(png: bytes) -> bytes:
    with Image.open(io.BytesIO(png), formats=("PNG",)) as im:
        return small(im)


def video_parts(mp4: bytes) -> dict[str, bytes]:
    """The video as it is kept, and its first picture. The engine writes an MP4 in pieces, of which an iPhone doesn't know the length: the same picture and sound
    are packed again as an ordinary one, in memory, with nothing in it but MARK."""
    out, first = io.BytesIO(), None
    try:
        with av.open(io.BytesIO(mp4), format="mp4") as old:
            first = next(old.decode(video=0)).to_image()
            old.seek(0)
            with av.open(out, "w", format="mp4") as new:
                new.metadata["comment"] = MARK
                tracks = {s.index: new.add_stream_from_template(s) for s in old.streams if s.type in ("video", "audio")}
                for packet in old.demux([s for s in old.streams if s.index in tracks]):
                    if packet.dts is not None:
                        packet.stream = tracks[packet.stream.index]
                        new.mux(packet)
    except (av.error.FFmpegError, StopIteration, ValueError):
        raise engine.Failed("The image engine sent something that is not a video.") from None
    return {"video": out.getvalue(), "thumb": small(first)}


def open_photo(text: Any) -> Image.Image:
    """The photo to edit, from the form. Only the pixels go on: no place, camera or name that was hidden in the file. It is not stored."""
    try:
        return files.open_picture(base64.b64decode(text, validate=True))
    except files.FileError as e:
        raise engine.Wrong(str(e)) from None
    except (TypeError, ValueError):
        raise engine.Wrong("This file is not a photo that Dewdrop can open.") from None


def for_engine(photo: Image.Image, width: int, height: int) -> str:
    out = io.BytesIO()
    photo.resize((width, height), Image.Resampling.LANCZOS).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def public(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row[k] for k in ("id", "prompt", "settings", "created")}


def install(app: FastAPI, require_session: Callable) -> None:
    settings = app.state.settings
    app.state.drawings = {}
    app.state.image_times = {}                                                    # how long jobs took, for the progress bar; in memory only
    presets = app.state.image_presets = engine.presets()                       # a mistake in presets.toml stops the start, not the first image
    store = Store(settings.IMAGES_DIR) if settings.IMAGES_DIR and settings.VAULT_KEY else None

    def who(request: Request, unlocked: bool = True) -> str | Response:
        r = require_session(request, app.state.db)
        if isinstance(r, Response):
            return r
        if not allowed(settings, r[0], r[1]["rights"]):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if unlocked:
            app.state.db.require_open(r[0])
        return r[0]

    @app.get("/api/images")
    def list_(request: Request, before: int = 0) -> Response:
        u = who(request)
        if isinstance(u, Response):
            return u
        rows = app.state.db.list_images(u, max(0, before), PAGE)
        return JSONResponse({"images": [public(r) for r in rows], "more": len(rows) == PAGE})

    @app.get("/api/images/now")
    def now(request: Request) -> Response:
        u = who(request, unlocked=False)
        if isinstance(u, Response):
            return u
        d = app.state.drawings.get(u)
        return JSONResponse(d.now() if d else {"running": False, "made": [], "error": ""})

    @app.get("/api/images/model")
    async def model(request: Request) -> Response:
        u = who(request, unlocked=False)
        return u if isinstance(u, Response) else JSONResponse(await gateway.model_state(settings, model="image"))

    @app.post("/api/images/model")
    async def pick(request: Request) -> Response:
        u = who(request)
        return u if isinstance(u, Response) else JSONResponse(await gateway.model_state(settings, pick=True, model="image"))

    @app.post("/api/images/stop")
    async def stop(request: Request) -> Response:
        u = who(request, unlocked=False)
        if isinstance(u, Response):
            return u
        if is_drawing(app, u):
            app.state.drawings[u].task.cancel()
        return JSONResponse({"ok": True})

    @app.post("/api/images")
    async def make(request: Request) -> Response:
        """{"sealed": the form as JSON, encrypted to this server's key}. Answers at once; /api/images/now tells how far it is."""
        u = who(request)
        if isinstance(u, Response):
            return u
        try:
            ready(u)
        except No as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        try:
            form = json.loads(app.state.courier.open_text((await request.json()).get("sealed"), u, LABEL, SEALED_MOST))
            if not isinstance(form, dict):
                raise ValueError
        except (vault.VaultError, ValueError, AttributeError):
            return JSONResponse({"error": "resend"}, status_code=400)              # the server restarted: its key is another one
        try:
            return JSONResponse((await begin(u, form)).now(), status_code=202)
        except No as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)

    def ready(username: str) -> None:
        if not app.state.db.lock_info(username)["on"]:
            raise No("Images need the passkey lock. Switch it on in Settings first.", 409)
        if is_drawing(app, username):
            raise No("Something is already being made.", 409)

    async def begin(u: str, form: dict[str, Any], chat: dict[str, Any] | None = None) -> Drawing:
        """Start one job for an account that may (`allowed`): the page's form, or what the model asks for in a chat (drawing.py). `chat` is what the rules
        need to know of that chat. No says why it doesn't start."""
        ready(u)
        try:
            photo = await asyncio.to_thread(open_photo, form["photo"]) if form.get("photo") is not None else None
            job, remember = engine.job(presets, form, photo.size if photo else None)
        except engine.Wrong as e:
            raise No(str(e)) from None
        why = rules.check({**{k: job[k] for k in ("prompt", "width", "height")}, "count": job.get("count", 1), "made_today": app.state.db.images_today(u),
                           "photo": photo is not None, **(chat or {})}, u)
        if why:
            raise No(why, rule=True)
        if chat and chat.get("from"):
            remember["from"] = chat["from"]                                       # which picture of the chat it was made of
        if photo:
            job["photo"] = await asyncio.to_thread(for_engine, photo, job["width"], job["height"])
        ready(u)                                                                  # another one began while the photo was opened
        # one picture after another, and Wan 2.2 draws with two models, one after the other
        like = (remember["model"], job["width"], job["height"], job.get("frames"), job.get("count", 1), photo is not None)
        far = HowFar(app.state.image_times.get(like) or engine.takes(presets, remember, job), job["steps"], 2 if "high_steps" in job else job.get("count", 1))
        d = app.state.drawings[u] = Drawing(job.get("count", 1), "frames" in job, far)
        d.like = like
        d.task = asyncio.create_task(run(u, d, job, form["prompt"].strip(), remember))      # takes this request's unlocked key along
        return d

    app.state.begin_image, app.state.image_store = begin, store

    def keep(username: str, event: dict[str, Any], prompt: str, remember: dict[str, Any]) -> int:
        """Encrypt and store one picture or video: first the files, then the row with their key."""
        name, key = store.save(username, video_parts(event["mp4"]) if "mp4" in event else {"image": event["png"], "thumb": thumbnail(event["png"])})
        try:
            return app.state.db.add_image(username, name, key, prompt, remember)
        except BaseException:
            store.delete(name)
            raise

    async def run(username: str, d: Drawing, job: dict[str, Any], prompt: str, remember: dict[str, Any]) -> None:
        st = d.state
        try:
            model = await gateway.model_state(settings, pick=True, model="image")
            if model["state"] not in ("ready", "switching", "waiting"):
                raise engine.Failed(model.get("detail") or "The image model is not available right now.")
            async for event in engine.draw(settings.GATEWAY_URL, settings.GATEWAY_KEY, job, verify=inside.verify(settings)):
                if "png" in event or "mp4" in event:
                    d.heard({"stage": "saving"})
                    if d.far and (took := d.far.learned(time.monotonic())):
                        app.state.image_times[d.like] = took                      # the next one like it is estimated better
                    saving = asyncio.ensure_future(asyncio.to_thread(keep, username, event, prompt, {**remember, "seed": remember["seed"] + event["n"]}))
                    try:
                        st["made"].append(await asyncio.shield(saving))
                    except asyncio.CancelledError:                                # Stop while it is being stored: it is finished, so it counts
                        st["made"].append(await saving)
                        raise
                else:
                    d.heard(event)
        except asyncio.CancelledError:
            st["error"] = "Stopped." if len(st["made"]) < d.state["count"] else ""
        except engine.Failed as e:
            st["error"] = str(e)
        except vault.Locked:
            st["error"] = "The passkey lock changed, so this image could not be kept."
        except OSError:
            log.exception("an image could not be stored")
            st["error"] = "The image could not be stored. The disk may be full."
        except Exception as e:                                                    # only the kind: a message could hold the text
            log.error("an image failed: %s", type(e).__name__)
            st["error"] = "Something went wrong with this image."
        finally:
            d.ended = time.monotonic()
            st["running"] = False

    @app.get("/api/images/{image_id}/{part}")
    def picture(image_id: int, part: str, request: Request) -> Response:
        u = who(request)
        if isinstance(u, Response):
            return u
        row = app.state.db.get_image(image_id, u) if part in TYPES else None
        if row is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            data = store.open(u, row["file"], row["key"], part)
        except Damaged:
            return JSONResponse({"error": "This image can't be opened."}, status_code=404)
        kind, ending = TYPES[part]
        return Response(data, media_type=kind, headers={"Cache-Control": "no-store", "Content-Disposition": f'inline; filename="dewdrop-{image_id}.{ending}"'})

    @app.delete("/api/images/{image_id}")
    def delete(image_id: int, request: Request) -> Response:
        u = who(request)
        if isinstance(u, Response):
            return u
        name = app.state.db.delete_image(image_id, u)
        if name is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        store.delete(name)
        return JSONResponse({"ok": True})
