"""A pretend Scopeo and pretend downloads, for the tests and for trying the real model (try_model.py)."""

import json

import httpx

from agent.parts import Reader
from helper.services import Downloads, Scopeo

FILMS = [
    {
        "media_type": "movie",
        "tmdb_id": 101,
        "title": "The Quiet Harbour",
        "year": 2026,
        "genres": "thriller, drama",
        "score": 7.4,
        "state": "none",
        "runtime": 112,
        "overview": "A lighthouse keeper finds a boat without a crew and starts to doubt his own memory.",
    },
    {
        "media_type": "movie",
        "tmdb_id": 102,
        "title": "Paper Moons",
        "year": 2026,
        "genres": "comedy",
        "score": 6.8,
        "state": "here",
    },
    {
        "media_type": "tv",
        "tmdb_id": 103,
        "title": "North Line",
        "year": 2025,
        "genres": "crime, thriller",
        "score": 8.1,
        "state": "none",
    },
    {
        "media_type": "movie",
        "tmdb_id": 104,
        "title": "Glass Winter",
        "year": 2026,
        "genres": "thriller",
        "score": 6.9,
        "state": "requested",
    },
]
AMELIE = {
    "media_type": "movie",
    "tmdb_id": 194,
    "title": "Amélie",
    "year": 2001,
    "genres": "comedy, romance",
    "score": 7.9,
    "state": "none",
    "runtime": 122,
    "overview": "A shy waitress in Montmartre secretly changes the lives of the people around her.",
}
FRENCH = [
    {"media_type": "movie", "tmdb_id": 200 + n, "title": title, "year": year, "genres": genres, "score": 8.0, "state": "none"}
    for n, (title, year, genres) in enumerate(
        [("Le Trou", 1960, "drama, crime"), ("La Jetée", 1962, "science fiction"), ("Z", 1969, "thriller"), ("Vivre Sa Vie", 1962, "drama")]
    )
]
SLOW = {"media_type": "movie", "tmdb_id": 5, "title": "Lantern Street", "year": 2007, "genres": "drama", "state": "downloading"}
DEAD = {"media_type": "movie", "tmdb_id": 6, "title": "Old Bridge", "year": 1961, "genres": "drama", "state": "downloading"}
GOOD = {"media_type": "movie", "tmdb_id": 7, "title": "Red Kite", "year": 2024, "genres": "action", "state": "downloading"}
MINE = [SLOW, DEAD, GOOD]
ROW = {
    "percent": 2,
    "speed": 45000,
    "sharers": 3,
    "sharers_listed": 27,
    "size": 2100000000,
    "seconds_left": 21600,
    "running": 3000,
    "quality": "1080p",
    "season": None,
    "finished": False,
    "why": "few_sharers",
    "other_copy_helps": True,
}
STATUS = {
    5: ROW,
    6: ROW | {"percent": 0, "speed": 0, "sharers": 0, "sharers_listed": 0, "seconds_left": None, "why": "nobody_shares"},
    7: ROW
    | {
        "percent": 63,
        "speed": 4000000,
        "sharers": 40,
        "sharers_listed": 210,
        "seconds_left": 600,
        "why": "normal",
        "other_copy_helps": False,
    },
}
COPIES = {
    5: [
        {"id": "secret-id-1", "quality": "1080p", "size": 5400000000, "sharers": 41, "languages": ["English"]},
        {"id": "secret-id-2", "quality": "1080p", "size": 4500000000, "sharers": 12, "languages": ["Italian", "English"]},
    ],
    6: [],
}


def scopeo(seen: list | None = None) -> Scopeo:
    def answer(r: httpx.Request) -> httpx.Response:
        what, body = r.url.path.rsplit("/", 1)[1], json.loads(r.content)
        if seen is not None:
            seen.append((what, body, r.headers.get("authorization")))
        if what == "requests":
            return httpx.Response(200, json={"rows": MINE})
        if what == "add":
            return httpx.Response(200, json={"code": "added" if body["tmdb_id"] != 104 else "already_requested"})
        if what == "mine":
            return httpx.Response(200, json={"mine": body["tmdb_id"] in (5, 6, 7)})
        if body.get("language") == "french":
            return httpx.Response(200, json={"rows": FRENCH})
        if body["kind"] == "similar":
            return httpx.Response(200, json={"rows": [FILMS[0], FILMS[3]]})
        if "amélie" in body.get("words", "").lower() or "amelie" in body.get("words", "").lower():
            return httpx.Response(200, json={"rows": [AMELIE]})
        words, genre = body.get("words", "").lower(), body.get("genre", "").lower()
        return httpx.Response(
            200,
            json={
                "rows": [
                    f
                    for f in FILMS + MINE
                    if words in f["title"].lower()
                    and genre in f["genres"]
                    and (body["kind"] != "library" or f["state"] == "here")
                ][:10]
            },
        )

    return Scopeo("http://scopeo", "k", httpx.MockTransport(answer))


def downloads(seen: list | None = None) -> Downloads:
    def answer(r: httpx.Request) -> httpx.Response:
        _, what, _, tmdb = r.url.path.split("/")
        if seen is not None:
            seen.append((what, int(tmdb)))
        if int(tmdb) not in STATUS:
            return httpx.Response(409, json={"code": "not_here"})
        return httpx.Response(
            200,
            json={"downloads": [STATUS[int(tmdb)]], "in_library": False}
            if what == "status"
            else {"copies": COPIES.get(int(tmdb), []), "replaces": True},
        )

    return Downloads("http://copies", httpx.MockTransport(answer))


PAGES = [{"title": f"Page {n}", "url": f"https://example.org/{n}", "text": f"Lantern Street won {n} prizes. " * 60} for n in range(1, 7)]


def web(seen: list | None = None, pages: list | None = None) -> Reader:
    """The web part of the owner's assistant, which answers every search with the same pages."""

    def answer(r: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(("web", json.loads(r.content)))
        return httpx.Response(200, json={"ok": True, "text": "", "sources": PAGES if pages is None else pages})

    return Reader("http://web", httpx.MockTransport(answer))
