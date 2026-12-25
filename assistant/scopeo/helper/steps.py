"""The steps that the model can choose from, and the form in which it chooses one.

The form is a JSON schema that the model server enforces while the model writes. The model cannot name a film or a copy that was
not found, and it cannot choose a card that the person did not ask for.
"""
from __future__ import annotations

import re

from reader.registry import Tool

# The model likes to prepare a card for everything. It may only do so when the person's own words ask for one.
_YES = r"^\W*(ja|yes|oke|ok|okay|graag|doe maar|sure|goed|prima)\b"
CARD_WORDS = {
    "request_film": re.compile(
        rf"(?i){_YES}|\b(aanvra\w*|aangevraagd|vraag\b.*\baan|request\w*|toevoeg\w*|voeg\b.*\btoe|add|download|regel|haal|get me"
        r"|wil\b.*\b(hebben|zien|kijken)|want to (see|watch))\b"),
    "use_other_copy": re.compile(
        rf"(?i){_YES}|\b(wissel\w*|switch\w*|probeer|try|neem|pak|kies|vervang\w*|replace|use|gebruik"
        r"|(andere|snellere|betere) (versie|kopie)\b.*\b(nemen|proberen|pakken|kiezen))\b"),
}

# "Something that is here already" or "for tonight": then we look in the library first, whatever list the model picks.
WANTS_LIBRARY = re.compile(
    r"(?i)\b(er al (is|zijn|staat|staan)|al (hier|klaar)|(hier|klaar) ?staa[nt]|in jellyfin|bibliotheek|vanavond|meteen"
    r"|direct (te )?kijken|nu (te )?(kijken|zien)"
    r"|already (here|there|have)|you (already )?have|in the library|tonight|right now|right away|watch now)\b")

# "Look it up online": then it has to search the web before it may answer.
WANTS_WEB = re.compile(
    r"(?i)\b(op (het )?(internet|web)|online|google\w*|the (web|internet))\b")


def cards_asked_for(question: str) -> set[str]:
    """The steps with a card that this question allows."""
    return {step for step, words in CARD_WORDS.items() if words.search(question)}


def _text(about: str) -> dict:
    return {"type": "string", "description": about}


_FILM = _text("The mark of the film or series, such as F1.")
_COPY = _text("The mark of the copy that other_copies gave, such as C1.")
_WORDS = _text("Words from the title. Only for kind search.")
_GENRE = _text("A genre in English, such as thriller. Only when the person asks for one.")
_SEASON = {"type": "integer", "description": "Season of a series, when the person named one.", "minimum": 1, "maximum": 60}
_KIND = {
    "type": "string", "enum": ["new", "popular", "cinema", "search", "library"],
    "description": "new: recently released. popular: liked now. cinema: now in De Uitkijk. search: a title. "
                   "library: already here to watch."}


def _step(name: str, about: str, params: dict | None = None, required: tuple[str, ...] = ()) -> Tool:
    # Question runs the steps itself (question.py, do_<name>), so the function that belongs to a Tool stays empty.
    return Tool(name, about, params or {}, required, lambda: "")


STEPS: dict[str, Tool] = {step.name: step for step in [
    _step("my_requests", "What this person asked for here, and how far each one is."),
    _step("find_films", "Find films and series: new, popular, in the cinema, in the library, or by title.",
          {"kind": _KIND, "words": _WORDS, "genre": _GENRE}, ("kind",)),
    _step("guess_titles",
          "When the person describes a film but does not know the title: up to 3 real titles that you think it could be, from any "
          "country, as they are known in English or in the original language. Only what the search finds comes back.",
          {f"title{n}": _text("A title, without the year.") for n in (1, 2, 3)}, ("title1",)),
    _step("similar_films", "Films or series that are like this one.", {"film": _FILM}, ("film",)),
    _step("why_slow", "How the download of a film goes and why it is slow or stuck.", {"film": _FILM}, ("film",)),
    _step("other_copies", "Other copies of a film that is slow, which may be faster.", {"film": _FILM}, ("film",)),
    _step("search_web",
          "Search the web for something about a film, series, actor or maker that the other steps do not know: prizes, the cast, "
          "reviews, how it ends, when a new season or film comes out.",
          {"words": _text("What to search for in a few words, with the title and what the person wants to know.")}, ("words",)),
    _step("request_film", "Put a card on the page with which the person can request this film or series.",
          {"film": _FILM, "season": _SEASON}, ("film",)),
    _step("use_other_copy", "Put a card on the page with which the person can switch to another copy.",
          {"film": _FILM, "copy": _COPY}, ("film", "copy")),
]}


def steps_text(web: bool) -> str:
    """The same list as text, for the instructions of the model. web: with the step that searches the web."""
    return "\n".join(
        f"- {step.name}: {step.description}" + "".join(f" {name}: {about['description']}" for name, about in step.params.items())
        for step in STEPS.values() if web or step.name != "search_web")


def _shape(name: str, about: dict, films: list[str], copies: list[str]) -> dict:
    """What the model may fill in for one argument."""
    if name == "film":
        return {"enum": films}
    if name == "copy":
        return {"enum": copies}
    if "enum" in about:
        return {"enum": about["enum"]}
    if about["type"] == "string":
        return {"type": "string", "maxLength": 60}
    return {"type": "integer", "minimum": about["minimum"], "maximum": about["maximum"]}


def form(films: list[str], copies: list[str], cards: set[str], web: bool = False, must_search: bool = False) -> dict:
    """The form for the next step, with the marks that were found so far and the cards that are allowed now.

    web: it may search the web. must_search: the person asked for that, so it cannot answer before it did.
    """
    def option(name: str, params: dict, required: tuple[str, ...]) -> dict:
        fields = {key: _shape(key, about, films, copies) for key, about in params.items()}
        return {"type": "object", "properties": {"step": {"const": name}, **fields},
                "required": ["step", *required], "additionalProperties": False}

    def possible(step: Tool) -> bool:
        return (("film" not in step.params or bool(films)) and ("copy" not in step.params or bool(copies))
                and (step.name not in CARD_WORDS or step.name in cards) and (step.name != "search_web" or web))

    options = [] if web and must_search else [option("answer", {}, ())]
    options += [option(step.name, step.params, step.required) for step in STEPS.values() if possible(step)]
    return {"type": "json_schema", "json_schema": {"name": "step", "strict": True, "schema": {"anyOf": options}}}
