# Agent: the assistant itself

Takes a question, lets the local model pick look tools from the [reader](../reader/README.md), and answers in words. It holds no
keys, has no account on the cluster and can change nothing.

```
page (terminal app, passkey) --> agent --> model (llama.cpp)
                                   |
                                   +-----> reader --> cluster, downloads, repos
```

- `GET /chat` the open conversation with every tool step, `POST /chat {"text"}`, `POST /stop`, `POST /new`. The page asks for it
  again and again, so an answer goes on when the phone locks.
- One question at a time, at most 6 tool calls. The same call is not repeated.
- The model has room for 8k tokens: `fit()` in `loop.py` keeps the newest tool result whole and shortens older text.
- Tool results are marked as data. That helps, but the real protection is that no tool here can change anything.
- A command in an answer stays only if a tool result has it word for word (`only_real_commands`): the model makes commands up.
- No login of its own: only the terminal app may connect (NetworkPolicy), and that app checks the passkey.

Settings: `MODEL_URL`, `READER_URL`, `AGENT_DB` (default `/data/agent.db`, the last 30 conversations). `make agent-test` runs the tests.
