# Shared tools

Code that both programs of this repo use: Dewdrop ([`chat/`](../chat/README.md)) and the homelab assistant
([`assistant/`](../assistant/README.md)).

```
chat/  ------>  tools/webtools  <------  assistant/
   \_______________  never  _______________/
```

| File | What | Used by |
|---|---|---|
| `webtools/pages.py` | `fetch_page`: opens a web page and returns its text, only from public addresses | both |
| `webtools/search.py` | `web_search`: asks a SearXNG search server. `within`: does a page belong to a website | both |
| `webtools/pubmed.py` | medical articles from PubMed and PubMed Central | Dewdrop |
| `webtools/errors.py` | `ToolError`: "this did not work", in words that may be shown | both |
| `check_boundaries.py` | stops an import between Dewdrop and the assistant; part of `make lint` | the checks |

## What belongs here
A function belongs here when all of this is true:
- **It remembers nothing.** It gets a question and an HTTP client, and returns an answer. No database, no user, no chat.
- **It has no secrets of ours** and does not know who calls it. (Dewdrop's optional free PubMed key is read from the environment.)
- **It could be useful to both.** Otherwise it stays with the program that uses it.

How a tool is offered to the model, and what the page shows, differs for each program and stays there:
`chat/coder/tools.py` for Dewdrop, `assistant/reader/reader/web.py` for the assistant.

## Safety of `fetch_page`
The model or a search result picks the address, so it could point at something inside the home network. Therefore an address must be
public, and this is checked again after every redirect. There is a limit on size and time. A page that asks "are you a robot" is
refused, never bypassed.

## Changing something here
A change reaches both programs, so run the tests of both:
```
make -C tools test
make chat-test
make -C assistant reader-test
```
The code has to work with Python 3.11 and 3.12, because the two programs use different versions. **A merge to `main` that changes
`webtools/` also releases a new Dewdrop.** The assistant only changes when its image is updated in the homelab repo.
Write the change in [CHANGELOG.md](CHANGELOG.md).
