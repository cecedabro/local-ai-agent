# Agent: the assistant itself

Takes a question, lets the local model think and pick tools, and answers in words with its sources. It holds no keys and has no
account on the cluster. A change goes to [hands](../hands/README.md), which asks the owner first.

```
page (terminal app, passkey) --> agent --> model (llama.cpp)
                                   |
                                   +-----> reader --> cluster, downloads, repos, documentation
                                   +-----> web -----> SearXNG and public pages (same image as reader, no keys)
                                   +-----> hands ---> a card for the owner; only after "approve" something changes
```

- `GET /chat` the open conversation with every tool step, `POST /chat {"text"}`, `POST /stop`, `POST /new`. The page asks for it
  again and again, so an answer goes on when the phone locks.
- One question at a time, at most 6 tool calls. The same call is not repeated.
- Every step is a thought or a tool. Thoughts are shown to the owner and never sent back to the model as facts.
- Sources are numbered over the whole answer; a number that no tool gave is removed.
- A magnet link is taken from the owner's own message by the code, never from the model.
- The agent waits for the owner's answer to a card. It cannot approve: it has no key and no way to that address.
- The model has room for 16k tokens: `fit()` in `texts.py` keeps the newest tool result whole and shortens older text.
- Tool results are marked as data. That helps, but the real protection is that every change needs the owner's button.
- The model makes commands up, so a command that no tool gave word for word in this conversation is shown with a warning (`mark_commands`).
- The system message is the same every time, and the time of day goes behind the question. The model keeps what it has read as long as
  the start does not change; with the time in front, every question took 35 seconds more.
- `POST /chat {"text", "web": true}` (the web button): the first step is always a web search.
- `GET /files?path=` is for the owner's files tab: what the reader can read, plus this assistant's own instructions and tools.
- No login of its own: only the terminal app may connect (NetworkPolicy), and that app checks the passkey.

Settings: `MODEL_URL`, `READER_URL`, `WEB_URL`, `HANDS_URL` (the last two may be empty), `AGENT_DB` (default `/data/agent.db`, the last 30 conversations), `BUSY_PORT` (a port that only says if it is busy, for the film helper in Scopeo; off when empty). `make -C assistant agent-test` runs the tests.

## Where things are
| File | What |
|---|---|
| `agent/app.py` | the addresses that the terminal app uses |
| `agent/loop.py` | one question from start to end: ask the model, run a tool, ask again |
| `agent/prompts.py` | what the model is told |
| `agent/model.py` | talks to the model server and reads the answer while it is written |
| `agent/parts.py` | talks to `reader`, `web` and `hands` |
| `agent/texts.py` | shortens, checks and marks texts: sources, commands, the room that is left |
| `agent/store.py` | the conversations, in SQLite |
