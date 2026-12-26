# The film helper inside Scopeo

People who use Scopeo can ask why a film is slow, look for films, add them to their requests, and prepare another copy. It uses the same model as
the owner's assistant, but nothing else of it: no terminal, files, logs, servers, chats or approve button. Live since 2026-12-25, for administrators only.

| Part | Port | Who may call it | Has |
|---|---|---|---|
| `talk` | 8080 `POST /ask` | Scopeo, with a key | the model, Scopeo's own look-ups, the looking door of `copies`, the web search of the assistant |
| `copies` (`ROLE=copies`) | 8080 `GET /status/…`, `GET /copies/…` | `talk` | the keys of Radarr, Sonarr and qBittorrent |
| `copies` | 8081 `POST /switch` | Scopeo, with another key | the same |

## Rules that the code keeps, not the model
- **One thing it does at once: add films to the person's own requests.** Only when their own words ask for it (`ADD_WORDS` in `steps.py`; a
  question for ideas or a web page never does). Scopeo makes the request as that person, at most five for a question, and only titles it gave us
  in this conversation. The page then says what was added, with an undo link. "Added" in an answer comes from Scopeo's reply.
- **For anything else it can only put a card on the page**, also only when the person's words ask for one. Scopeo runs a card after a tap.
- **It fills in a form.** Each step is a small form that only has the films and copies found during this question.
- **Facts do not come from the model.** Numbers and lists go to the page straight from the look-ups. The reason why something is slow is a
  fixed sentence (`words.py`). The model only words the explanation, and that can still be clumsy or wrong.
- **Guessing a title** from a description is allowed, but only titles that Scopeo's search returns are shown.
- **Own requests only.** Before it looks at a download it asks Scopeo if the title is this person's request.
- **Release names stay in `copies`.** Strangers write them. The model and Scopeo get quality, size, sharers, language and an id made here.
- **Another copy** is never the running one, has the same quality, and is allowed by the profile. The new one is added first; only then the old
  one is removed, so a refusal changes nothing. An id works once, for 10 minutes and one title; at most 2 switches per title in 24 hours (counted
  since the last start).
- **The web** is searched by the assistant's own web part (`ROLE=web` of the reader), which has no keys. At most two searches for a question.
  Only the search words go out. An answer can only name a page by a number that was really found, and a page can never cause a card.
- **The owner goes first.** It looks at the owner's assistant (`BUSY_PORT` there) before every step. Then one question at a time, three in line.

## `POST /ask`
`Authorization: Bearer <ASK_KEY>`
```json
{"conversation": "16 to 64 letters or digits", "language": "nl", "messages": [{"role": "user", "text": "Waarom duurt dit zo lang?"}],
 "page": {"media_type": "movie", "tmdb_id": 5, "title": "Example", "year": 2007, "state": "downloading"},
 "named": []}
```
At most 6 messages of 1500 characters, the last one from the user. `page` may be left out. `named`: at most 6 titles like `page`, the ones under the last answer. `state`: `none`, `requested`, `downloading` or `here`.
Closing the connection stops the work, also in the model. The answer is one JSON object per line:

| `type` | Fields |
|---|---|
| `status` | `code`, `text`: what it is doing; also `waiting` |
| `facts` | `kind`: `download` or `copies`; `media_type`, `tmdb_id`, `items`. A copy has a `copy_id`, so the page can put its own button there |
| `sources` | `items`: `n`, `title`, `url` (https) of pages from the web; sent right after a search, and the numbers count on |
| `text` | `delta`: plain text; `[1]` in it is the number of a source |
| `titles` | `items`: `tmdb_id`, `media_type`, `title`, `year` of the titles it named |
| `proposal` | `action`: `request` (`seasons`: a list, or null: let the person choose) or `try_other_copy` (`copy_id`, `quality`, `size`, `sharers`); `media_type`, `tmdb_id`, `title` |
| `added` | `media_type`, `tmdb_id`: Scopeo just added this to the requests |
| `error` | `code`, `text`; the last line |
| `done` | the last line |

## What Scopeo has to answer
`POST {SCOPEO_URL}/internal/assistant/<what>` with `Authorization: Bearer <SCOPEO_KEY>` and `conversation` in the body. Scopeo looks up the person.

| `<what>` | Body | Answer |
|---|---|---|
| `requests` | | `{"rows": [title]}` |
| `films` | `kind` (`new`, `popular`, `best`, `cinema`, `search`, `library`), `words`, `genre` (English), and if asked for `language` (English name), `from_year`, `to_year`, `only` (`movie` or `tv`) | `{"rows": [title]}`, at most 12 |
| `films` | `kind`: `similar`, `media_type`, `tmdb_id` | the same, at most 8 |
| `mine` | `media_type`, `tmdb_id` | `{"mine": true}` |
| `add` | `media_type`, `tmdb_id`, `season` (0 for a film) | `{"code": "added"}`, or another code from `ERROR` in `words.py` |

A title: `media_type`, `tmdb_id`, `title`, `year`, `genres` (one text), `score`, `state`, and if known `runtime` (minutes) and `overview` (200 characters;
the model only sees it for `search` and `similar`).

## `POST /switch`
`Authorization: Bearer <SWITCH_KEY>`, `{"copy_id", "media_type", "tmdb_id"}`. **Scopeo checks first whose request it is.** `{"ok": true}`, or 409 with `code` and
`text` (Dutch and English).

## Settings
`talk`: `ASK_KEY`, `SCOPEO_URL`, `SCOPEO_KEY`, `COPIES_URL`, `MODEL_URL`, `OWNER_BUSY_URL`, `WEB_URL` (without it there is no web search). `copies`: `ROLE=copies`, `SWITCH_KEY`, and the
`RADARR_`, `SONARR_` and `QBITTORRENT_` settings of the reader. A key has at least 32 characters; without one the door stays shut.

## Where things are
| File | What |
|---|---|
| `helper/app.py` | the web services: `talk`, and the two doors of `copies` |
| `helper/talk.py` | the line of people, and one question from start to end |
| `helper/steps.py` | the steps the model can choose, and the form it fills in |
| `helper/question.py` | the steps themselves, and what was found during one question |
| `helper/copies.py` | why a download is slow, other copies, and the switch |
| `helper/marks.py` | the marks F1 and C1: finding them and hiding them |
| `helper/prompts.py`, `words.py` | what the model is told; the fixed sentences in Dutch and English |
| `helper/services.py` | talks to Scopeo, `copies` and the owner's assistant |

## Trying it
`make -C assistant scopeo-test`. With the real model and pretend films: `python assistant/scopeo/tests/try_model.py <address of the model> [case numbers]`.
