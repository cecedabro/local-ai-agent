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
- The model has room for 16k tokens: `fit()` in `loop.py` keeps the newest tool result whole and shortens older text.
- Tool results are marked as data. That helps, but the real protection is that every change needs the owner's button.
- A command in an answer stays only if a tool result has it word for word (`only_real_commands`): the model makes commands up.
  One that looks like the documentation is kept with the label "not checked".
- No login of its own: only the terminal app may connect (NetworkPolicy), and that app checks the passkey.

Settings: `MODEL_URL`, `READER_URL`, `WEB_URL`, `HANDS_URL` (the last two may be empty), `AGENT_DB` (default `/data/agent.db`, the last 30 conversations). `make agent-test` runs the tests.
