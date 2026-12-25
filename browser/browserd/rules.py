"""What the model may do in the browser by itself, what needs the user's yes, and what it may never do. Human-owned (security code).

The rules look at the element, not at the model's reasons, because a page can talk the model into anything. What is not known to be harmless
is asked. Three answers: OK, ASK, or a sentence that says why it is never possible.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

OK, ASK = "ok", "ask"
# Only takes a filter away. The button's text must end with it.
_FILTER = re.compile(r"(?:\b(?:verwijder|wis|reset|clear|remove)(?: alle| all)? filters?|\bfilters? (?:wissen|verwijderen))\W*$", re.I)
FREE_TEXT = 100                # characters the model may type in a search box without asking

_SEARCH = re.compile(r"search|zoek|query|(?:^|[\s_-])q(?:$|[\s_-])|trefwoord|keyword", re.I)
_SECRET = re.compile(r"passw|wachtwoord|\bpin\b|pincode|one-time|\botp\b|\bcvc\b|\bcvv\b|cc-|card.?number|kaartnummer|\biban\b|\bbsn\b|2fa|"
                     r"verificat|verification", re.I)
# Words of buttons that only look: they must start the button's text, and no word of RISKY may be in it.
_HARMLESS = re.compile(r"(?:search|zoek(?:en)?|find|vind|filters?|filteren|sort(?:eer|eren)?|more|meer|show|toon|view|bekijk|lees|read|load|laad|next|volgende|"
                       r"prev(?:ious)?|vorige|menu|close|sluit(?:en)?|open|back|terug|expand|collapse|uitklappen|inklappen|details?|reset|wis|clear|"
                       r"reject|decline|weiger(?:en)?|alles weigeren|only necessary|alleen noodzakelijke?|necessary|\d+|[<>‹›«»×✕]|today|vandaag|week|month|"
                       r"maand|day|dag|agenda|calendar|rooster|timetable|tab)\b|^[<>‹›«»×✕]$", re.I)
_RISKY = re.compile(r"\b(?:send|submit|verstuur|verstuurd?en|verzend(?:en)?|indienen|inleveren|buy|koop|kopen|order|bestel(?:len|ling)?|pay|betaal|betalen|bid|bod|"
                    r"bieden|bied|delete|verwijder(?:en)?|remove|accept(?:eer|eren)?|akkoord|agree|sign(?: ?up)?|register|registreer|log ?out|sign ?out|uitloggen|"
                    r"afmelden|unsubscribe|uitschrijven|inschrijven|aanmelden|subscribe|abonneer|book|boek|reserve|reserveer|reserveren|confirm|bevestig(?:en)?|"
                    r"publish|publiceer|plaats(?:en)?|post|reply|reageer|reageren|bericht|message|contact|save|opslaan|share|delen|deel|cart|winkelwagen|"
                    r"winkelmand(?:je)?|basket|checkout|afrekenen|follow|volgen|like|favoriet|bewaar|bewaren|call|bellen|upload|transfer|overmaken|cancel|"
                    r"annuleer|annuleren|apply|solliciteer|change|wijzig(?:en)?|edit|bewerk(?:en)?|start|begin|poging|attempt)\b", re.I)
_RISKY_PATH = re.compile(r"log-?out|sign-?out|uitloggen|afmelden|unsubscribe|uitschrijven|delete|remove|verwijder|checkout|add-?to-?cart|confirm|approve", re.I)


def host_of(url: str) -> str:
    """The site of an address, without www.; empty when there is none."""
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def on_site(url: str, sites: list[str]) -> bool:
    host = host_of(url)
    return bool(host) and urlsplit(url).scheme in ("http", "https") and any(host == s or host.endswith("." + s) for s in sites)


def is_search(el: dict) -> bool:
    return bool(el["search"] or _SEARCH.search(el["hints"]))


def click(el: dict) -> str:
    name, kind = " ".join(el["name"].split()), el["kind"]
    if el["type"] == "file":
        return "files can't be uploaded here"
    if el["download"]:
        return "downloads are off in this browser"
    href = el["href"]
    if kind == "link" and href:
        scheme = urlsplit(href).scheme.lower() if ":" in href else ""
        if scheme in ("http", "https"):
            parts = urlsplit(href)
            risky = _RISKY_PATH.search(parts.path + "?" + parts.query) or (len(name) <= 30 and _RISKY.match(name))
            return ASK if risky else OK
        if scheme != "javascript":
            return "this link opens another program"
    if kind in ("tab", "field"):
        return OK
    if kind in ("checkbox", "radio", "option", "select"):
        return ASK if el["method"] == "post" else OK
    if el["method"] == "post" and el["submits"]:
        return ASK
    if len(name) <= 60 and _FILTER.search(name) and not _RISKY.search(_FILTER.sub("", name)):
        return OK
    if _RISKY.search(name):
        return ASK
    if (el["submits"] and el["method"] == "get" and is_search(el)) or el["expands"]:
        return OK
    return OK if len(name) <= 40 and _HARMLESS.match(name) else ASK


def fill(el: dict, text: str, enter: bool, one_site: bool) -> str:
    """one_site: the model has seen only this site in this answer. If not, a page could make it carry text from one site to another."""
    if el["type"] in ("password", "file") or _SECRET.search(el["hints"]):
        return "only the user can fill this in: ask them to take over with browser_login"
    if el["kind"] != "field":
        return "this is not a text field"
    if el["method"] == "post" and not el["search"]:
        return ASK
    if one_site and not enter and re.fullmatch(r"\d{1,6}", text):          # a highest price, a year: sends nothing by itself
        return OK
    return OK if is_search(el) and one_site and len(text) <= FREE_TEXT else ASK
