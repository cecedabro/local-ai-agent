# The homelab assistant

A small AI model that runs at home and helps the owner with the homelab: it looks why something is slow or broken, searches better
downloads, reads documentation, and prepares changes. It lives in a web page for the phone, next to a real terminal.

It never changes anything by itself. Every change is a card with the exact action, and only the owner's button starts it.

Dewdrop, the public chat app, is a different program in [`chat/`](../chat/README.md). The two share only [`tools/`](../tools/README.md).

## The parts
Each part is a small program in its own container, so each has only the rights and keys that it needs.

| Folder | What it does | May reach | Does not have |
|---|---|---|---|
| [`terminal/`](terminal/README.md) | the web page: sign-in, a real shell, and the tabs of the assistant | everything the owner may | |
| [`agent/`](agent/README.md) | takes a question, lets the model choose tools, writes the answer | the model and the parts below | keys, an account on the cluster |
| [`reader/`](reader/README.md) | tools that look: cluster, downloads, repos, documentation | the cluster and the download programs, only to read | a way to change something |
| `reader/` as **web** | the same program with only the web tools | the internet | keys, the cluster, the repos |
| [`hands/`](hands/README.md) | tools that change something, after the owner's button | a few fixed actions | a way to approve by itself |
| [`scopeo/`](scopeo/README.md) | a small film helper for the people who use Scopeo; not deployed yet | the model and film look-ups | everything else in this table |

## How a question travels
1. The owner types "why is this film slow?" in the page. `terminal` checks who it is and passes the question to `agent`.
2. `agent` sends the question and the list of tools to the model. The model answers with the name of a tool, such as `download_status`.
3. `agent` calls that tool in `reader`. Plain code looks it up and returns a short text. The model never gets a key or a shell.
4. Steps 2 and 3 repeat, at most 6 times, until the model answers in words.
5. When the model picks a tool that changes something, `hands` writes a card. The page shows it and `agent` waits. After "approve",
   `hands` does exactly what is on the card.

The page asks for the state of the chat again and again, so an answer goes on when the phone locks.

## Words in this code
| Word | Meaning |
|---|---|
| tool | a fixed function that the model may ask for, with a name, a description and arguments |
| step | one thought or one tool call of the model; the page shows them all |
| card | a change that waits for the owner's yes |
| plan, run | the two halves of a change: `plan_…` looks up and writes the card, `run_…` does it later |
| `ToolError` | "this did not work", in words that the model or the owner may see |

## How to add something
**A tool that only looks**
1. Write a function that returns text, in the file of its subject in `reader/reader/` (`cluster.py`, `media.py`, `repos.py`, …).
   Raise `ToolError` with a clear sentence when it cannot answer. Keep the text short: the model has little memory.
2. Add it to the list in `build()` in `reader/reader/app.py`. The description is what the model reads to choose, so say when to use it.
3. Add the two texts for the page ("checking …", "checked …") to `DOING` in `terminal/terminal/static/ai.js`.
4. Add a test in `reader/tests/`, against a pretend server.

**A tool that changes something**
1. Write `plan_<name>` and `run_<name>` in `hands/hands/actions.py`. `plan` changes nothing and puts everything on the card that
   matters. `run` gets only what `plan` wrote down.
2. Add it to the list in `build()` in `hands/hands/app.py`, and test both halves and the refusals.
3. New rights in the cluster (a role, a key, a network rule) are in the homelab repo and need the owner's approval first.

**A tab in the page**
1. Add the button and the section to `terminal/terminal/static/index.html`, and its name to `pick()` in `app.js`.
2. Put its code in its own file, with an `open…` and a `close…` function, as `files.js` does.

**Something that Dewdrop could use too:** when it needs no key, account or knowledge of this home, it belongs in `tools/`.

## Rules for the code
- What must never go wrong is in the code, not in the instructions of the model. A model can ignore an instruction.
- Text from outside (logs, web pages, names of torrents) is data. It is cleaned, marked as data, and never put on the page as HTML.
- A module starts with what it is for. A function says what it returns and why, when its name does not.
- No real addresses, logs or keys in this repo: it is public.

## Tests
From the root of the repo:
```
make -C assistant test                    # everything below, except the browser
make -C assistant reader-test             # or terminal-test, agent-test, hands-test, scopeo-test
make -C assistant terminal-browser-test   # the page in a real browser; CHROME_BIN picks which one
```
The tests use pretend servers. They need no cluster, model or key.

## Going live
A merge to `main` builds an image for each part that changed and does nothing else. The homelab repo names the exact image that runs
(`apps/projects/assistant/`), so going live, and going back, is a change of that line. What changed is in the [change log](CHANGELOG.md).
