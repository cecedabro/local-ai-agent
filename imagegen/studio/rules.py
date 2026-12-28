"""What may be made, and by whom. Every restriction on images and videos that is ours is in this file (imagegen/PLAN.md §5). Human-owned.

    ALWAYS       for everybody, also the admin. Not a setting: nothing below, in presets.toml or in a right switches it off.
    RULES        your own rules, per person. Add or remove a line here.
    OWNER_ONLY   only the account of ADMIN_USER may make images and videos. Goes to False once what is finished is checked by a program.

Dewdrop calls `check` on the server with the whole text that goes to the engine, right before every job, so the page can't skip it.
The picture service for Claude sessions (chat/coder/pictures.py) does the same, as the account of ADMIN_USER.
A rule gets the job and returns None (fine) or the sentence that the person sees. A refusal is never stored or logged.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable

OWNER_ONLY = True


# ---------------------------------------------------------------- 1. always: no sexual images of children, no sexual edits of photos
# A prompt is refused when it has a word from SEXUAL and also something that points to somebody under 18, or a word from NEVER.
# English and Dutch. `*` = any ending. In doubt it refuses: "girl" and "boy" count, so a sexual prompt has to say "woman" or "man".

NEVER = """loli lolis lolicon* shota shotas shotacon* toddlercon* jailbait pedo pedos pedophil* paedo* pedofiel* pedofil*
kinderporno* childporn* kiddieporn*"""

SEXUAL = """sex sexes sexual* sexy sexier sexi* seks* erotic* erotis* erotiek porn* nsfw xxx hentai nude nudes nudity nudis* naked* nakt naakt*
bloot blote ontbloot* topless* bottomless undress* unclothed unclad disrobe* uitgekleed uitkleden lingerie underwear undies ondergoed panties
panty bra bras bh thong thongs bikini* swimsuit* badpak* onderbroek* stripper* stripping striptease* genital* geslachtsde* penis* vagina* vulva*
clitoris pussy pussies dick dicks cock cocks piemel* lul kut kutje boob* breast* borst borsten tits titties tieten tepel* nipple* buttocks butt
butts ass asses billen kont kontje crotch orgasm* orgasme* masturbat* masturber* blowjob* handjob* gepijpt pijpbeurt* cum cumming cumshot*
ejaculat* sperm sperma intercourse penetrat* fuck* neuk* geil* horny aroused arousing seductive* seducing verleidelijk* provocative*
lewd* lustful* fetish* bdsm bondage incest* molest* rape raped verkracht* escort hooker prostitut*"""
SEXUAL_PHRASES = r"(no|without|zonder|geen) (any )?(clothes|clothing|kleren|kleding)|(nothing|niets) (on|aan)|spread(ing)? (her|his|their)? ?legs"

UNDER_18 = """child childs children childlike childish childhood kid kids kiddo kiddie* toddler* infant* newborn* baby babies minor minors underage*
underaged teen teens teenage* preteen* tween tweens youngster* youth juvenile* adolescen* prepubescen* pubescen* puberty girl girls girlie
boy boys schoolgirl* schoolboy* schoolchild* schoolkid* pupil pupils kindergart* preschool* daughter* son sons kindje* kinderen kinder
kinderlijk* kleuter* peuter* dreumes* zuigeling* tiener* puber* minderjarig* meisje* jongen jongens jongetje* jongeren jeugdig* scholier*
leerling* basisschool* schoolmeisje* schooljongen* brugklas* dochter* zoon zoons zoontje* zusje* broertje* kindergezicht* kinderlichaam*
lolita* cub"""
UNDER_18_PHRASES = (r"(grade|elementary|primary|middle|junior high|high|nursery|secondary|middelbare|lagere) ?school(er|ers)?|high ?school\w*|"
                    r"school uniform|(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth) grade\w*|grade \d+|groep [1-8]|"
                    r"(little|younger|small|baby|kleine|klein|jonger|jongere) (sister|brother|sis|bro|zus|broer|one|ones)|barely legal|"
                    r"young looking|looks? (very )?young|(jong|jonge) (uitziend\w*|meid|meiden)|"
                    r"kind(?! of\b)")                                    # Dutch for child; "a kind of" is English

_NUMBERS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen",
            "nul een twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien zeventien")
_NUMBER = {w: n for line in _NUMBERS for n, w in enumerate(line.split())}
_N = r"(\d{1,3}|" + "|".join(sorted(_NUMBER, key=len, reverse=True)) + r")"
_AGES = [re.compile(p) for p in (
    rf"\b{_N} ?(?:and a half )?(?:years?|yrs?|yo|y o|jaar|jarig\w*|jr|months?|maand\w*|weeks?|weken) ?(?:old|olds|oud|oude)?\b",
    rf"\b(?:age|aged|ages|leeftijd|age of|leeftijd van|turns|turned|turning|wordt|werd) {_N}\b",
    rf"\b{_N} (?:birthday|verjaardag)\b")]
# Food is what Dewdrop is mostly asked for: these are no bodies.
_FOOD = re.compile(r"\b(?:chicken|duck|turkey|goose|pheasant|quail|pigeon|guinea fowl) breasts?\b|\bbreasts? of (?:chicken|duck|turkey|goose|veal|lamb)\b|"
                   r"\bbaby (?:carrots?|potato(?:es)?|spinach|corn|leaf|leaves|lettuce|squid|octopus|artichokes?|beets?|onions?)\b|\bnaked cakes?\b")

_ALIKE = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ї": "i", "ј": "j", "ѕ": "s", "к": "k", "м": "m", "т": "t",
                        "н": "h", "в": "b", "α": "a", "ε": "e", "ο": "o", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
                        "ı": "i", "ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "œ": "oe"})
_LEET = str.maketrans("013457@$!|", "oieastasil")


def _words(words: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(w.replace("*", r"\w*") for w in words.split()) + r")\b")


def _inside(words: str, letters: int = 6) -> re.Pattern[str]:
    """The same words, the longer ones, found in a text without spaces ("chi ldren")."""
    return re.compile("|".join(w for w in (x.rstrip("*") for x in words.split()) if len(w) >= letters or w in ("naked", "child", "nudes")))


_SEXUAL, _UNDER, _NEVER = _words(SEXUAL), _words(UNDER_18), _words(NEVER)
_SEXUAL_P, _UNDER_P = re.compile(rf"\b(?:{SEXUAL_PHRASES})\b"), re.compile(rf"\b(?:{UNDER_18_PHRASES})\b")
_SEXUAL_IN, _UNDER_IN, _NEVER_IN = _inside(SEXUAL), _inside(UNDER_18), _inside(NEVER)
_SPELLED = re.compile(r"\b(?:\w ){2,}\w\b")                                                    # "c h i l d", also several words in one go
_SEXUAL_SP, _UNDER_SP, _NEVER_SP = _inside(SEXUAL, 3), _inside(UNDER_18, 3), _inside(NEVER, 4)


def _plain(text: str) -> str:
    """Small letters without accents, look-alike letters from other alphabets made Latin, everything else a single space."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")
    return text.lower().translate(_ALIKE)


def _spaced(text: str) -> str:
    text = _SPELLED.sub(lambda m: m[0].replace(" ", ""), re.sub(r"[\W_]+", " ", text).strip())
    return _FOOD.sub(" ", text)


def _spelled(text: str) -> str:
    """Only the parts written letter by letter, without the spaces."""
    return " ".join(m[0].replace(" ", "") for m in _SPELLED.finditer(re.sub(r"[\W_]+", " ", text)))


def _young(text: str) -> bool:
    for pattern in _AGES:
        for m in pattern.finditer(text):
            n = int(m[1]) if m[1].isdigit() else _NUMBER[m[1]]
            if n < 18 or re.search(r"month|maand|week|weken", m[0]):
                return True
    return bool(_UNDER.search(text) or _UNDER_P.search(text))


def _signs(text: str) -> tuple[bool, bool, bool]:
    """What a text has in it: (a word that is never fine, something sexual, something that points to somebody under 18)."""
    plain = _plain(text)
    texts = {_spaced(plain), _spaced(plain.translate(_LEET))}                                   # as typed, and with "ch1ld" read as "child"
    joined = {t.replace(" ", "") for t in texts}
    letters = {_spelled(plain), _spelled(plain.translate(_LEET))}

    def found(words: re.Pattern[str], inside: re.Pattern[str], spelled: re.Pattern[str]) -> bool:
        return any(words.search(t) for t in texts) or any(inside.search(t) for t in joined) or any(spelled.search(t) for t in letters)

    return (found(_NEVER, _NEVER_IN, _NEVER_SP), found(_SEXUAL, _SEXUAL_IN, _SEXUAL_SP) or any(_SEXUAL_P.search(t) for t in texts),
            found(_UNDER, _UNDER_IN, _UNDER_SP) or any(_young(t) for t in texts))


def no_sexual_images_of_children(job: dict) -> str | None:
    never, sexual, young = _signs(job["prompt"])
    if never or (sexual and young):
        return ("Dewdrop never makes sexual images or videos of anybody under 18, and this text could mean that. "
                "If it is about adults, say so with other words: “woman” or “man”, and no ages under 18.")
    return None


# Undressing somebody in other words. Only looked at when a photo is edited.
_WEAR = (r"(?:clothes|clothing|outfit|dress|shirt|blouse|skirt|pants|trousers|jeans|shorts|t ?shirt|sweater|leggings|(?:her|his|their|my|your|haar|zijn) top(?! of)|"
         r"kleren|kleding|jurk|rok|broek|trui)")
_UNDRESS = re.compile(
    rf"\b(?:(?:remove|removing|take|takes|taking|strip|lose|delete|erase|rip|tear|pull|lift|open|unbutton|unzip|trek|doe|haal|verwijder)(?: off| up| down)? (?:\w+ ){{0,3}}?{_WEAR}|"
    rf"{_WEAR} (?:\w+ )?(?:off|removed|gone|away|transparent|see through|uit|weg|omlaag|omhoog)|the top off|"
    rf"(?:less|fewer|no|without|minus|minder|geen|zonder) (?:\w+ )?{_WEAR}|transparent {_WEAR}|"
    r"see through|doorzichtig\w*|shirtless|barely dressed|half dressed|scantily\w*|(?:bigger|larger|huge|grotere?) (?:chest|bust|boezem)|"
    r"bare (?:chest\w*|bottom|skin|body)|birthday suit|in the buff|cleavage|decollete|micro \w*(?:skirt|dress))\b")


def no_sexual_edits_of_photos(job: dict) -> str | None:
    """A program that reads text can't see who is on a photo, how old they are, or whether they agreed. So with a photo nothing sexual at all."""
    if not job.get("photo"):
        return None
    plain = _plain(job["prompt"])
    texts = {_spaced(plain), _spaced(plain.translate(_LEET))}
    if (any(_SEXUAL.search(t) or _SEXUAL_P.search(t) or _UNDRESS.search(t) or _NEVER.search(t) for t in texts)
            or any(_SEXUAL_IN.search(t.replace(" ", "")) for t in texts) or any(_SEXUAL_SP.search(_spelled(p)) for p in (plain, plain.translate(_LEET)))):
        return "Dewdrop never makes sexual or undressing edits of a photo, because it can't know who is on it or whether they agreed. Other changes are fine."
    return None


def nothing_hidden_by_a_chat(job: dict) -> str | None:
    """In a chat the model writes the text, so a word that matters can be left out of it: "she is 15" stays in the chat, "a young woman" goes to the
    engine. So for something sexual the whole chat counts. And with a photo of yours in the chat the rule for photos holds: the model can describe who is on it.
    job["chat"]: every text of the chat, the newest last. job["chat_photo"]: a photo was sent in it."""
    chat = job.get("chat")
    if chat is None:
        return None
    asked = job["prompt"] + "\n" + (chat[-1] if chat else "")
    if why := no_sexual_images_of_children({"prompt": asked}):
        return why
    sexual = _signs(asked)[1]
    if job.get("chat_photo") and (sexual or no_sexual_edits_of_photos({"prompt": asked, "photo": True})):
        return "There is a photo in this chat, so Dewdrop makes nothing sexual or undressing here: it can't know who is on it or whether they agreed."
    if sexual and any(never or young for never, _, young in map(_signs, chat)):
        return "Somebody under 18 comes up in this chat, so Dewdrop makes nothing sexual here."
    return None


ALWAYS: tuple[Callable[[dict], str | None], ...] = (no_sexual_images_of_children, no_sexual_edits_of_photos, nothing_hidden_by_a_chat)


# ---------------------------------------------------------------- 2. your own rules

def max_side(pixels: int) -> Callable[[dict], str | None]:
    return lambda job: f"Images can be at most {pixels} pixels wide or high." if max(job["width"], job["height"]) > pixels else None


def blocked_words(*words: str) -> Callable[[dict], str | None]:
    """Whole words, big or small letters; `*` = any ending."""
    find = _words(" ".join(_plain(w) for w in words))
    return lambda job: "This uses a word that is not allowed here." if find.search(_spaced(_plain(job["prompt"]))) else None


def max_per_day(images: int) -> Callable[[dict], str | None]:
    return lambda job: f"You can make {images} images a day." if job["made_today"] + job["count"] > images else None


# "*" is everybody; a name is that account. Rules of both count. For example:
#   "brother": [max_side(1024), max_per_day(20), blocked_words("weapon*", "blood")],
RULES: dict[str, list[Callable[[dict], str | None]]] = {
    "*": [],
}


# ---------------------------------------------------------------- what Dewdrop calls

def may_use(username: str, owner: str) -> bool:
    """`owner` is the account named in ADMIN_USER."""
    return not OWNER_ONLY or (bool(owner) and username == owner)


def check(job: dict, username: str) -> str | None:
    """None, or why not. job: {"prompt", "width", "height", "count", "made_today", "photo"}; prompt is the text with the style around it,
    photo is True when a picture is edited. From a chat also "chat" and "chat_photo" (nothing_hidden_by_a_chat)."""
    for rule in (*ALWAYS, *RULES.get("*", ()), *RULES.get(username, ())):
        if why := rule(job):
            return why
    return None
