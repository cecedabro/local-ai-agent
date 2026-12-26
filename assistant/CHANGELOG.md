# Change log of the homelab assistant

Newest first. Add a line for every change that somebody can notice, in the same pull request. "Merged" is not "live": what runs is
decided in the homelab repo, see [Going live](README.md#going-live).

## 2026-12-26: the film helper adds films (not live yet)
- When someone asks for it in so many words, the film helper adds films to that person's own requests at once (`add_films`), at most five and
  never more than the number they named. A question such as "can those be added?" adds nothing. A series needs a season that the person named.
- It finds films by language, years, and the highest scores, so "good French films from the sixties" comes from Scopeo itself.
- It no longer says that a film cannot be added when it is only not here yet.
- "Add those" works: the films under the last answer go along with the question (`named`).
- Dutch answers about English pages no longer start in English.

## 2026-12-26
**Film helper for Scopeo** 
- New: it can search the web, for prizes, the cast, reviews or a new season. It uses the web search of the owner's assistant, and the
  answer has numbers that lead to the pages.
- "Look it up online" always searches first.

**Web search**
- The default address of the search engine is its full name inside the cluster. With the short name the question went to the VPN gateway.

## 2026-12-25
**The code in clear parts** (no change in what it does)
- The web search and the safe page reader moved to [`tools/`](../tools/README.md) and are shared with Dewdrop.
- The assistant has its own `Makefile`: `make reader-test` is now `make -C assistant reader-test`.
- `agent/loop.py` and `scopeo/helper/talk.py` were split into small files with one job each. Long functions in the other parts too.
- Explanations with every module and with the functions that need one, this change log, and an overview in [README.md](README.md).
- `make lint` checks that Dewdrop and the assistant never use each other's code.

**Film helper for Scopeo** (live, for the owner's account only)
- A film that the model only pointed at with a mark gets its title in the answer. Before, that left a gap: "such as and".
- It suggests at most three films, and says how far a download is only when that was the question.
- Marks such as "C1" never show up in an answer, also not while it is still being written.
- When other copies were found, the answer points to their buttons. It no longer says that there are none.
- Which films are here already is said by the code. The model mixed that up in longer lists.
- "Something for tonight" looks in the library first.

## 2026-12-24
- New: the film helper for Scopeo, with its own steps and without any right of the owner's assistant (#82, not deployed).
- Fixed: a search for other releases shows which one is downloading already, and a duplicate is refused before there is a card (#80).
- New: a files tab, answers with headings and tables, a web button, grey suggestions in the shell (#78).
- Commands that no tool gave word for word are shown with a warning (#78).
- The first word of an answer comes much sooner, because the start of the instructions never changes (#78).
- New: changes after approval: restart an app, download a release, replace a stuck download, add or remove a torrent (#75).
- New: documentation of Kubernetes, k3s and Linux inside the image, web search with sources, visible thinking (#75).
- The terminal app listens on its own local address (#77).

## 2026-12-23
- Fixes after the first day with the real model, and ssh from the terminal to other devices of the owner (#74).
- New: the assistant, with a tab to ask and a tab to watch every step (#73).
- New: the first 14 looking tools, including why a torrent is slow (#71).
- Fixed: the last column of the terminal fell off the page (#70).
- New: the terminal: a web page with a passkey and a real shell that keeps running (#69).
