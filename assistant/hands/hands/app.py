"""Two doors. 8080, for the agent: ask for an action and see how it went. 8081, for the terminal app: approve or decline.
The agent cannot reach the second door (network policy), and it needs a key that the agent does not have."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import threading
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from reader.cluster import SA, Kube
from reader.media import Arr, Qbit
from reader.registry import Tool, ToolError, check, clean, number, text

from .actions import RESTART, Hands
from .cards import Cards

log = logging.getLogger("uvicorn.error")


def build(hands: Hands) -> dict[str, tuple[Tool, object]]:
    """name -> (what the model sees plus the plan, the run)."""
    reason = text("Why, in one short sentence.")
    title = text("Title or a few words of it.")

    def tool(name: str, about: str, params: dict, required: tuple[str, ...]) -> tuple[Tool, object]:
        return Tool(
            name, about + " Asks the owner first.", {**params, "reason": reason}, required, getattr(hands, "plan_" + name)
        ), getattr(hands, "run_" + name)

    return {
        t[0].name: t
        for t in [
            tool("restart_app", "Restart one app.", {"app": {"type": "string", "enum": RESTART}}, ("app",)),
            tool(
                "download_release",
                "Download one release that find_movie_releases or find_episode_releases showed.",
                {
                    "title": title,
                    "release": text("The full release name, copied exactly."),
                    "season": number("Only for a series.", 0, 99),
                    "episode": number("Only for one episode.", 1, 2000),
                },
                ("title", "release"),
            ),
            tool(
                "replace_stuck_download",
                "Replace a slow or stuck download: removes it and tries up to 3 other releases until one runs.",
                {"title": title, "max_gb": number("Largest size in GB; 20 when left out.", 1, 200)},
                ("title",),
            ),
            tool("remove_torrent", "Remove one torrent. Files of a finished one stay.", {"title": title}, ("title",)),
            tool(
                "add_torrent",
                "Add the magnet link that the owner pasted in the chat.",
                {"kind": {"type": "string", "enum": ["film", "series", "other"]}},
                ("kind",),
            ),
        ]
    }


class Ask(BaseModel):
    """A request of the agent."""

    name: str
    arguments: dict = {}
    magnet: str = Field("", max_length=5000)  # filled in by the agent's code from the owner's own message


class Decide(BaseModel):
    """The owner's answer to a card: "approve", "decline", or "text" with something typed."""

    id: str
    answer: str
    text: str = Field("", max_length=1000)


def agent_door(tools: dict, cards: Cards) -> FastAPI:
    """Port 8080: the list of tools, ask for a card, look how it goes, take it back. Nothing here can approve."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/tools")
    def listed() -> list[dict]:
        return [t.schema() for t, _ in tools.values()]

    @app.post("/propose")
    def propose(ask: Ask) -> dict:
        tool = tools.get(ask.name, (None,))[0]
        if not tool:
            return {"ok": False, "text": "there is no such tool"}
        try:
            args = check(tool, ask.arguments)
            reason = clean(args.pop("reason", ""), 200).replace("\n", " ")
            if ask.name == "add_torrent":
                args["magnet"] = ask.magnet
            plan = tool.run(**args)
        except ToolError as e:
            return {"ok": False, "text": clean(str(e), 500)}
        except Exception as e:  # noqa: BLE001
            log.error("plan of %s failed: %s", ask.name, type(e).__name__)
            return {"ok": False, "text": "this could not be prepared; the reason is in the log of hands"}
        lines = [clean(x, 400).replace("\n", " ") for x in plan.lines]
        card = cards.add(ask.name, clean(plan.title, 200).replace("\n", " "), lines, reason, plan.data)
        if not card:
            return {"ok": False, "text": "another request still waits for the owner's answer"}
        log.info("card %s: %s", card, plan.title)
        return {"ok": True, "id": card, "text": "\n".join([plan.title, *lines])}

    @app.get("/cards/{card}")
    def card(card: str) -> dict:
        got = cards.get(card)
        if not got:
            raise HTTPException(404)
        return {k: got[k] for k in ("id", "status", "note")}

    @app.post("/cancel/{card}")
    def cancel(card: str) -> dict:
        return {"ok": cards.settle(card, "cancelled") is not None}

    return app


def owner_door(tools: dict, cards: Cards, key: str) -> FastAPI:
    """Port 8081: the cards for the page, and the owner's answer. Every request needs the key."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def allowed(given: str) -> None:
        if len(key) < 32 or not hmac.compare_digest(given.encode(), key.encode()):  # no key set: nobody may
            raise HTTPException(403)

    def work(card: str, action: str, data: dict) -> None:
        try:
            note, status = tools[action][1](data, lambda x: cards.progress(card, "running", clean(x, 400))), "done"
        except ToolError as e:
            note, status = str(e), "failed"
        except Exception as e:  # noqa: BLE001
            log.exception("%s failed: %s", action, type(e).__name__)
            note, status = "it went wrong halfway; check it yourself", "failed"
        cards.progress(card, status, clean(note, 400))
        log.info("card %s: %s", card, status)

    @app.get("/cards")
    def listed(x_approve_key: str = Header("")) -> list[dict]:
        allowed(x_approve_key)
        return cards.recent()

    @app.post("/decide")
    def decide(answer: Decide, x_approve_key: str = Header("")) -> dict:
        allowed(x_approve_key)
        status = {"approve": "running", "decline": "declined", "text": "answered"}.get(answer.answer)
        if not status or (status == "answered" and not answer.text.strip()):
            raise HTTPException(422)
        got = cards.settle(answer.id, status, answer.text.strip() if status == "answered" else "")
        if not got:
            raise HTTPException(409, "this request is not waiting any more")
        log.info("card %s: the owner said %s", answer.id, answer.answer)
        if status == "running":
            threading.Thread(target=work, args=(answer.id, *got), daemon=True).start()
        return {"ok": True}

    return app


def main() -> None:
    """Both doors in one program, because they share the cards."""
    env = os.environ.get
    hands = Hands(
        Kube("https://kubernetes.default.svc", f"{SA}/token", f"{SA}/ca.crt"),
        Arr("Radarr", env("RADARR_URL", "http://radarr.media:7878"), env("RADARR_API_KEY", "")),
        Arr("Sonarr", env("SONARR_URL", "http://sonarr.media:8989"), env("SONARR_API_KEY", "")),
        Qbit(
            env("QBITTORRENT_URL", "http://qbittorrent.media:8080"), env("QBITTORRENT_USER", ""), env("QBITTORRENT_PASSWORD", "")
        ),
    )
    tools, cards = build(hands), Cards(Path(env("HANDS_DB", "/data/hands.db")))

    async def both() -> None:
        await asyncio.gather(
            *(
                uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, access_log=False)).serve()
                for app, port in ((agent_door(tools, cards), 8080), (owner_door(tools, cards, env("APPROVE_KEY", "")), 8081))
            )
        )

    asyncio.run(both())


if __name__ == "__main__":
    main()
