"""Sentences that must be right, so the code writes them and not the model. Each in Dutch and English."""

STATE = {
    "here": "already here to watch",
    "requested": "already requested by someone",
    "downloading": "is being downloaded",
    "none": "not here yet, can be requested",
}

WHY = {
    "normal": {"nl": "De download loopt goed.", "en": "The download is going well."},
    "finished": {
        "nl": "De download is klaar; de film wordt nu klaargezet.",
        "en": "The download is ready; the film is being put in place now.",
    },
    "just_started": {
        "nl": "De download is net begonnen; dit kan nog een paar minuten op gang komen.",
        "en": "The download has just started; it may need a few minutes to get going.",
    },
    "nobody_shares": {
        "nl": "De download staat stil, want niemand deelt deze versie nu.",
        "en": "The download stands still, because nobody shares this copy now.",
    },
    "nobody_reached": {
        "nl": "De download staat stil: er zijn wel mensen die deze versie delen ({all}), maar geen van hen is nu bereikbaar.",
        "en": "The download stands still: there are people who share this copy ({all}), but none of them can be reached now.",
    },
    "few_sharers": {
        "nl": "De download is traag, want er is maar met {n} van de {all} delers verbinding.",
        "en": "The download is slow, because only {n} of the {all} sharers are connected.",
    },
    "slow_sharers": {
        "nl": "De download is traag: de mensen die deze versie delen sturen weinig.",
        "en": "The download is slow: the people who share this copy send little.",
    },
    "in_line": {"nl": "De download wacht op andere downloads.", "en": "The download waits for other downloads."},
    "paused": {
        "nl": "De download staat op pauze. Alleen de beheerder kan dat veranderen.",
        "en": "The download is paused. Only the administrator can change that.",
    },
    "no_connection": {
        "nl": "Alle downloads staan stil, dus het ligt niet aan deze film. De beheerder moet ernaar kijken.",
        "en": "All downloads stand still, so it is not this film. The administrator has to look at it.",
    },
    "error": {
        "nl": "Er ging iets mis met de download. De beheerder moet ernaar kijken.",
        "en": "Something went wrong with the download. The administrator has to look at it.",
    },
    "nothing": {
        "nl": "Er wordt nu niets gedownload voor deze titel; er is nog geen geschikte versie gevonden of hij is nog niet uit.",
        "en": "Nothing is being downloaded for this title now; no suitable copy was found yet, or it is not out yet.",
    },
    "here": {"nl": "Deze film staat klaar om te kijken.", "en": "This film is ready to watch."},
}

WORDS = {
    "other": {"nl": "Een andere versie kan sneller zijn.", "en": "Another copy may be faster."},
    "no_copies": {
        "nl": "Er is geen andere goede versie in dezelfde kwaliteit; wachten is nu het beste.",
        "en": "There is no other good copy in the same quality; waiting is best now.",
    },
    "best_copy": {"nl": "De eerste versie heeft de meeste delers ({n}).", "en": "The first copy has the most sharers ({n})."},
    "here_now": {"nl": "Staat hier al klaar om te kijken: {titles}.", "en": "Here to watch now: {titles}."},
    "can_be_added": {
        "nl": "Staat hier nog niet, maar kan aan de aanvragen worden toegevoegd: {titles}.",
        "en": "Not here yet, but can be added to the requests: {titles}.",
    },
    "on_its_way": {"nl": "Is al aangevraagd en onderweg: {titles}.", "en": "Already requested and on its way: {titles}."},
    "added": {"nl": "Toegevoegd aan de aanvragen: {titles}.", "en": "Added to the requests: {titles}."},
    "pick_season": {
        "nl": "Nog niet toegevoegd: {titles}. Dat is een serie, dus kies eerst de seizoenen met de knop.",
        "en": "Not added yet: {titles}. That is a series, so first pick the seasons with the button.",
    },
    "card": {
        "nl": "Er staat nu een knop op de pagina. Er is nog niets veranderd; dat gebeurt pas als de persoon op de knop drukt.",
        "en": "There is a button on the page now. Nothing has changed yet; that happens only when the person presses it.",
    },
    "waiting": {
        "nl": "Even wachten, de assistent is nog bezig met iets anders.",
        "en": "One moment, the assistant is still busy with something else.",
    },
    "working": {"nl": "Nog bezig.", "en": "Still working."},
    "my_requests": {"nl": "Kijkt naar je aanvragen", "en": "Looking at your requests"},
    "find_films": {"nl": "Zoekt films en series", "en": "Looking for films and series"},
    "guess_titles": {"nl": "Zoekt welke film dit kan zijn", "en": "Looking which film this can be"},
    "similar_films": {"nl": "Zoekt iets wat erop lijkt", "en": "Looking for something like it"},
    "why_slow": {"nl": "Kijkt hoe de download loopt", "en": "Checking the download"},
    "other_copies": {"nl": "Zoekt andere versies", "en": "Looking for other copies"},
    "search_web": {"nl": "Zoekt op internet", "en": "Searching the web"},
    "add_films": {"nl": "Voegt toe aan je aanvragen", "en": "Adding to your requests"},
    "request_film": {"nl": "Zet een aanvraag klaar", "en": "Preparing a request"},
    "use_other_copy": {"nl": "Zet een andere versie klaar", "en": "Preparing another copy"},
}

ERROR = {
    "off": {
        "nl": "De assistent is nu niet bereikbaar. De rest van Scopeo werkt gewoon.",
        "en": "The assistant cannot be reached now. The rest of Scopeo works as usual.",
    },
    "busy": {
        "nl": "De assistent is nu bezig. Probeer het zo nog eens.",
        "en": "The assistant is busy now. Please try again in a moment.",
    },
    "other": {"nl": "Dat lukte niet. Probeer het zo nog eens.", "en": "That did not work. Please try again in a moment."},
    "too_long": {
        "nl": "Dit gesprek is te lang geworden. Begin een nieuw gesprek.",
        "en": "This conversation became too long. Please start a new one.",
    },
    "no_answer": {"nl": "Dit kon nu niet worden opgezocht.", "en": "This could not be looked up now."},
    "web_nothing": {"nl": "Op internet werd hierover niets gevonden.", "en": "Nothing was found about this on the web."},
    "web_enough": {"nl": "Er is al genoeg op internet gezocht.", "en": "The web was searched often enough."},
    "not_here": {"nl": "Deze titel is hier nog niet aangevraagd.", "en": "This title has not been requested here yet."},
    "not_yours": {
        "nl": "Deze persoon heeft deze titel niet zelf aangevraagd, dus over de download is hier niets te zien.",
        "en": "This person did not request this title, so nothing about its download can be shown here.",
    },
    "already_here": {"nl": "Deze film staat al klaar om te kijken.", "en": "This film is already here to watch."},
    "already_requested": {"nl": "Deze titel is al aangevraagd.", "en": "This title was already requested."},
    "nothing_downloading": {
        "nl": "Er wordt nu niets gedownload voor deze serie.",
        "en": "Nothing is being downloaded for this series now.",
    },
    "more_downloads": {
        "nl": "Er lopen meer downloads voor deze serie; een andere versie kiezen kan dan alleen de beheerder.",
        "en": "There is more than one download for this series; only the administrator can choose another copy then.",
    },
    "add_unsure": {
        "nl": "Het is niet zeker of dit is toegevoegd; de persoon kan dat bij de aanvragen zien.",
        "en": "It is not certain that this was added; the person can see that in the requests.",
    },
    "add_enough": {"nl": "Meer dan vijf titels per vraag kan niet.", "en": "Not more than five titles for one question."},
    "not_allowed": {"nl": "Scopeo staat deze aanvraag niet toe.", "en": "Scopeo does not allow this request."},
    "unknown_film": {
        "nl": "Deze film is in dit gesprek nog niet opgezocht; zoek hem eerst met find_films of my_requests.",
        "en": "This film was not looked up yet; first use find_films or my_requests.",
    },
    "unknown_copy": {
        "nl": "Deze versie is nog niet opgezocht; gebruik eerst other_copies.",
        "en": "This copy was not looked up yet; first use other_copies.",
    },
    "no_words": {"nl": "Er ontbreken woorden uit de titel.", "en": "Words from the title are missing."},
    "one_card": {
        "nl": "Er staat al een knop op de pagina; meer dan een per vraag kan niet.",
        "en": "There is already a button on the page; only one per question.",
    },
    "copy_unknown": {
        "nl": "Deze versie is niet meer geldig. Zoek opnieuw.",
        "en": "This copy is no longer valid. Please search again.",
    },
    "too_often": {
        "nl": "Voor deze titel is vandaag al vaak genoeg een andere versie geprobeerd.",
        "en": "Other copies were tried often enough for this title today.",
    },
    "changed_meanwhile": {
        "nl": "De download is intussen veranderd. Zoek opnieuw.",
        "en": "The download changed in the meantime. Please search again.",
    },
    "same_copy": {
        "nl": "Dit is dezelfde versie als die er al is. Er is niets veranderd.",
        "en": "This is the same copy as the one that is already there. Nothing was changed.",
    },
    "refused": {
        "nl": "Deze versie werd niet aangenomen. Er is niets veranderd.",
        "en": "This copy was not accepted. Nothing was changed.",
    },
}
