"""Marks: short names such as F2 for a film and C1 for a copy.

The model uses them instead of titles and ids, so it can only point at things that a step really found. The person never sees
them. The answer is sent while the model still writes it, so everything here has to work on half a sentence too.
"""
from __future__ import annotations

import re

# "[F2]" or "[F2, F5]", with the space before it
FILM_MARK = re.compile(r" ?\[(F\d{1,2}(?:, ?F\d{1,2})*)\]")

# "(C1)" goes away. "copy C1" becomes "copy 1", and a bare "C1" becomes "copy 1" too: the page lists the copies in that order.
COPY_WORD = r"(?:copy|copies|version|option|versies?|kopie|optie)"
COPY_IN_BRACKETS = re.compile(r" ?[\[(]C\d(?:, ?C\d)*[\])]")
COPY_MARK = re.compile(rf"(?i:(?P<before>\b{COPY_WORD} ))?\bC(?P<number>[1-9])\b(?: {COPY_WORD}\b)?")

# The end of an unfinished text that may still become a mark. We hold it back until the rest is there.
UNFINISHED = re.compile(
    r" ?[\[(][FC\d, ]{0,20}$"           # an open bracket: "[F"
    r"|\bC\d?(?: \w{0,8})?\Z"           # "C", "C1" or "C1 cop"
    r"| $")


def without_marks(text: str, language: str) -> str:
    """The text as the person may see it."""
    def copy(mark: re.Match) -> str:
        if mark["before"]:
            return mark["before"] + mark["number"]
        name = "versie " if language == "nl" else "copy "
        before = mark.string[:mark.start()].rstrip()
        starts_sentence = not before or before[-1] in ".!?"
        return (name.capitalize() if starts_sentence else name) + mark["number"]

    text = UNFINISHED.sub("", text)
    text = FILM_MARK.sub("", text)
    text = COPY_IN_BRACKETS.sub("", text)
    return COPY_MARK.sub(copy, text).lstrip()


def named_films(said: str, films: dict[str, dict]) -> list[str]:
    """The marks of the films in an answer, for the posters under it. First those with a mark, then those named only by title."""
    marked = [mark for found in FILM_MARK.findall(said) for mark in re.split(r", ?", found) if mark in films]
    # titles of up to three letters ("Up", "It") would be found in ordinary sentences
    by_title = [mark for mark, film in films.items()
                if len(film["title"]) > 3 and re.search(rf"\b{re.escape(film['title'])}(?!\w)", said)]
    return list(dict.fromkeys(marked + by_title))
