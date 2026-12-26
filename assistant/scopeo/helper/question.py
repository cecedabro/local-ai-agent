"""The steps themselves. A Question remembers what was found while one question is answered: the films, the copies, the card.

Every step sends the facts for the page itself and returns a text for the model. A line that starts with CONCLUSION is written
here and must be true; the model may only say it in other words. A proposal is a button on the page, and Scopeo does the work after
the person pressed it. The only step that changes something is add_films: it asks Scopeo to put films in the person's requests, and
steps.py only allows it when the person's own words ask for that.
"""
from __future__ import annotations

from collections.abc import Callable

from agent.parts import Reader
from reader.registry import ToolError, clean

from .services import Downloads, Scopeo
from .words import ERROR, STATE, WHY, WORDS

LIST = 12                     # films in one result
LIST_WITH_TEXT = 8            # ... when each has a short description
SEARCHES = 2                  # times that one question may search the web
PAGES = 4                     # pages that the model gets from one search
PAGE_TEXT = 1000              # ... with this many characters of each


class Question:
    """What is known during one question, and the steps that find more."""

    def __init__(self, scopeo: Scopeo, downloads: Downloads, conversation: str, language: str, page: dict | None,
                 send: Callable[[dict], None], library_first: bool = False, web: Reader | None = None,
                 named: list[dict] | None = None, most: int = 5) -> None:
        """page: the film whose page the person has open. send: gives an event to the page. web: the assistant's own web part.
        named: the films under the last answer, so that "add those" can point at them. most: how many titles this question may add."""
        self.scopeo, self.downloads, self.conversation = scopeo, downloads, conversation
        self.language, self.send, self.library_first = language, send, library_first
        self.films: dict[str, dict] = {}       # F1, F2, ... -> film
        self.copies: dict[str, dict] = {}      # C1, C2, ... -> copy
        self.web, self.searches, self.sources = web, 0, 0
        self.proposed = False                  # there is a card on the page
        self.added: list[str] = []             # titles that Scopeo really added
        self.most = most
        self.pick_season: list[str] = []       # series that were asked for without a season
        for film in [page, *(named or [])]:
            if film:
                self.add_film(film)

    def run(self, step: str, arguments: dict) -> str:
        """Does one step. Raises ToolError with a code from words.ERROR."""
        return getattr(self, "do_" + step)(**arguments)

    # ---- films
    def add_film(self, row: dict, mine: bool = False) -> str:
        """Remembers a film and returns its mark, or "" when the row makes no sense.

        Only fields that we know are taken over, each of the right kind and length. `mine` comes from the caller: what a row
        itself says about whose request it is does not count.
        """
        try:
            kind, tmdb = str(row["media_type"]), int(row["tmdb_id"])
        except (KeyError, TypeError, ValueError):
            return ""
        if kind not in ("movie", "tv") or tmdb < 1:
            return ""
        for mark, film in self.films.items():
            if (film["media_type"], film["tmdb_id"]) == (kind, tmdb):
                film["mine"] = film["mine"] or mine
                film["state"] = clean(str(row.get("state") or film["state"]), 20)
                return mark

        def field(name: str, limit: int) -> str:
            return clean(str(row.get(name) or ""), limit).replace("\n", " ")
        runtime = row.get("runtime")
        mark = f"F{len(self.films) + 1}"
        self.films[mark] = {
            "media_type": kind, "tmdb_id": tmdb, "mine": mine,
            "title": field("title", 100), "year": field("year", 4), "genres": field("genres", 60), "state": field("state", 20),
            "score": field("score", 4), "overview": field("overview", 200),
            "runtime": runtime if type(runtime) is int and 0 < runtime < 1000 else None}
        return mark

    def film_line(self, mark: str, about: bool = False) -> str:
        """A film as one line for the model. about: with its short description."""
        film = self.films[mark]
        details = [
            film["genres"],
            f"score {film['score']}" if film["score"] else "",
            f"{film['runtime']} minutes" if film["runtime"] else "",
            STATE.get(film["state"], ""),
        ]
        kind = "film" if film["media_type"] == "movie" else "series"
        line = ", ".join([f"{mark}: {film['title']} ({film['year'] or '?'})", kind, *filter(None, details)])
        return line + (f"\n  about: {film['overview']}" if about and film["overview"] else "")

    def _film(self, mark: str) -> dict:
        """The film that belongs to a mark."""
        film = self.films.get(mark.strip().strip("[]").upper())
        if not film:
            raise ToolError("unknown_film")
        return film

    def _my_film(self, mark: str) -> dict:
        """The same, but only when this person may see its download. Scopeo decides that; here only its yes is remembered."""
        film = self._film(mark)
        if not film["mine"]:
            answer = self.scopeo.look("mine", self.conversation, media_type=film["media_type"], tmdb_id=film["tmdb_id"])
            film["mine"] = answer.get("mine") is True
        if not film["mine"]:
            raise ToolError("not_yours")
        return film

    def _add_all(self, answer: dict, mine: bool = False, most: int = LIST) -> list[str]:
        """The marks of the films in an answer of Scopeo."""
        marks = [self.add_film(row, mine) for row in answer.get("rows", [])[:most] if isinstance(row, dict)]
        return list(dict.fromkeys(filter(None, marks)))

    def _listed(self, marks: list[str], about: bool = False) -> str:
        """A list for the model. The last line says what is here and what is not: in a longer list the model mixes that up."""
        if not marks:
            return "CONCLUSION: nothing found"
        here = [m for m in marks if self.films[m]["state"] == "here"]
        coming = [m for m in marks if self.films[m]["state"] in ("requested", "downloading")]
        free = [m for m in marks if m not in here + coming]
        conclusion = [
            WORDS[words][self.language].format(titles=", ".join(f"{self.films[m]['title']} [{m}]" for m in group))
            for words, group in (("here_now", here), ("on_its_way", coming), ("can_be_added", free)) if group]
        return "\n".join([*(self.film_line(m, about) for m in marks), "CONCLUSION: " + " ".join(conclusion)])

    def do_my_requests(self) -> str:
        marks = self._add_all(self.scopeo.look("requests", self.conversation), mine=True)
        return "\n".join(self.film_line(m) for m in marks) or "CONCLUSION: nothing found"

    def do_find_films(self, kind: str, words: str = "", genre: str = "", **filters: str | int) -> str:
        """A list from Scopeo. When the person wants something that is here already, the library goes first.

        filters: language, from_year, to_year and only, as in steps.py."""
        if kind == "search" and not words.strip():
            raise ToolError("no_words")

        def look(kind: str) -> dict:
            return self.scopeo.look("films", self.conversation, kind=kind, words=words[:80], genre=genre[:30], **filters)
        answer = look("library") if self.library_first and kind in ("new", "popular", "best") else {}
        if not answer.get("rows"):
            answer = look(kind)
        return self._listed(self._add_all(answer), about=kind == "search")

    def do_guess_titles(self, title1: str, title2: str = "", title3: str = "") -> str:
        """Searches for each title the model thinks of. What it made up is not found and disappears."""
        guesses = dict.fromkeys(title.strip()[:80] for title in (title1, title2, title3))
        rows = []
        for title in filter(None, guesses):
            rows += self.scopeo.look("films", self.conversation, kind="search", words=title, genre="").get("rows", [])[:3]
        return self._listed(self._add_all({"rows": rows}), about=True) + (
            "\nThese are guesses. Name only one that fits the description, and say that you are not sure; if none fits, say so.")

    def do_similar_films(self, film: str) -> str:
        like = self._film(film)
        answer = self.scopeo.look("films", self.conversation, kind="similar", media_type=like["media_type"], tmdb_id=like["tmdb_id"])
        return self._listed(self._add_all(answer, most=LIST_WITH_TEXT), about=True)

    # ---- downloads
    def _send_facts(self, kind: str, film: dict, items: list[dict], **more: object) -> None:
        """Numbers for the page. They go straight from the source to the page, so the model cannot change them."""
        self.send({"type": "facts", "kind": kind, "media_type": film["media_type"], "tmdb_id": film["tmdb_id"], "items": items, **more})

    def do_why_slow(self, film: str) -> str:
        """Only for the person's own request, or for an administrator."""
        mine = self._my_film(film)
        got = self.downloads.get("status", mine)
        rows, in_library = got.get("downloads", []), got.get("in_library", False)
        self._send_facts("download", mine, rows, in_library=in_library)
        if not rows:
            return "CONCLUSION: " + WHY["here" if in_library else "nothing"][self.language]
        return "\n".join(self._download_text(row) for row in rows[:5])

    def _download_text(self, row: dict) -> str:
        """One download for the model: how far it is, how long it takes, and why."""
        season = f"season {row['season']}: " if row.get("season") else ""
        seconds, left = row.get("seconds_left"), ""
        if seconds:
            left = f", about {max(1, round(seconds / 60))} minutes left" if seconds < 5400 else f", about {round(seconds / 3600)} hours left"
        reason = WHY.get(row["why"], WHY["error"])[self.language].format(n=row["sharers"], all=row["sharers_listed"])
        if row.get("other_copy_helps"):
            reason += " " + WORDS["other"][self.language]
        return f"{season}{row['percent']}% done{left}\nCONCLUSION: {reason}"

    def do_other_copies(self, film: str) -> str:
        """Copies that may be faster, the best one first."""
        mine = self._my_film(film)
        found = self.downloads.get("copies", mine).get("copies", [])
        title = (mine["media_type"], mine["tmdb_id"])
        self.copies = {f"C{n}": {**copy, "film": title} for n, copy in enumerate(found, 1)}
        # The page gets the id of each copy for its button. The model only gets the mark.
        self._send_facts("copies", mine, [
            {"copy_id": copy["id"], **{k: copy[k] for k in ("quality", "size", "sharers", "languages")}} for copy in found])
        if not found:
            return "CONCLUSION: " + WORDS["no_copies"][self.language]
        lines = [f"{mark}: {copy['sharers']} sharers, {copy['size'] / 1e9:.1f} GB, {copy['quality']}, {', '.join(copy['languages'])}"
                 for mark, copy in self.copies.items()]
        lines.append("The copy that is downloading now is not in this list.")
        lines.append("CONCLUSION: " + WORDS["best_copy"][self.language].format(n=found[0]["sharers"]))
        return "\n".join(lines)

    # ---- the web
    @property
    def may_search(self) -> bool:
        """True when there is a web part and this question has a search left."""
        return self.web is not None and self.searches < SEARCHES

    def do_search_web(self, words: str) -> str:
        """Pages from the web, each with a number that the answer can name. The page gets the same numbers with the addresses.

        The search itself is a tool of the owner's assistant. It runs in a part of its own without any keys.
        """
        if not self.may_search:
            raise ToolError("web_enough")
        self.searches += 1
        worked, _, found = self.web.call("web_search", {"query": clean(words, 100)})
        if not worked or not found:
            raise ToolError("web_nothing")
        shown, lines = [], []
        for page in found[:PAGES]:
            self.sources += 1
            title = clean(page["title"], 160).replace("\n", " ")
            shown.append({"n": self.sources, "title": title, "url": page["url"]})
            lines.append(f"[{self.sources}] {title}\n{clean(page['text'], PAGE_TEXT)}")
        self.send({"type": "sources", "items": shown})
        return "\n\n".join(lines)

    # ---- cards
    def _propose(self, action: str, film: dict, **more: object) -> str:
        """Puts a button on the page. One for each question, so it is always clear which one the answer is about."""
        if self.proposed:
            raise ToolError("one_card")
        self._card(action, film, **more)
        return "CONCLUSION: " + WORDS["card"][self.language]

    def _card(self, action: str, film: dict, **more: object) -> None:
        self.proposed = True
        self.send({"type": "proposal", "action": action, "media_type": film["media_type"], "tmdb_id": film["tmdb_id"],
                   "title": film["title"], **more})

    def do_add_films(self, film1: str, season: int = 0, **others: str) -> str:
        """Adds films to the requests, now. Scopeo checks each one again and says what became of it."""
        added, rest = [], []
        for mark in dict.fromkeys([film1, *others.values()]):
            if len(self.added) + len(added) + len(self.pick_season) >= self.most:
                break
            film = self._film(mark)
            code = self._add(film, season)
            if code == "added":
                film["state"] = "requested"
                added.append(film["title"])
                self.send({"type": "added", "media_type": film["media_type"], "tmdb_id": film["tmdb_id"]})
            elif code == "which_season":
                self.pick_season.append(film["title"])
                self._card("request", film, seasons=None)
                rest.append(WORDS["pick_season"][self.language].format(titles=film["title"]))
            else:
                rest.append(f"NOT DONE, {film['title']}: {ERROR.get(code, ERROR['add_unsure'])[self.language]}")
        self.added += added
        done = [WORDS["added"][self.language].format(titles=", ".join(added))] if added else []
        return "\n".join("CONCLUSION: " + line for line in done + rest)

    def _add(self, film: dict, season: int) -> str:
        """What Scopeo says about adding this film: "added", or a code from words.ERROR."""
        if film["media_type"] == "tv" and not season:
            return "which_season"
        try:
            answer = self.scopeo.look("add", self.conversation, media_type=film["media_type"], tmdb_id=film["tmdb_id"],
                                      season=season if film["media_type"] == "tv" else 0)
        except ToolError:
            return "add_unsure"                # it may have worked all the same
        return str(answer.get("code"))

    def do_request_film(self, film: str, season: int = 0) -> str:
        wanted = self._film(film)
        if wanted["state"] == "here":
            raise ToolError("already_here")
        if wanted["state"] in ("requested", "downloading"):
            raise ToolError("already_requested")
        return self._propose("request", wanted, seasons=[season] if season and wanted["media_type"] == "tv" else None)

    def do_use_other_copy(self, film: str, copy: str) -> str:
        wanted, chosen = self._film(film), self.copies.get(copy.strip().strip("[]").upper())
        if not chosen or chosen["film"] != (wanted["media_type"], wanted["tmdb_id"]):
            raise ToolError("unknown_copy")
        return self._propose("try_other_copy", wanted, copy_id=chosen["id"], quality=chosen["quality"], size=chosen["size"],
                             sharers=chosen["sharers"])
