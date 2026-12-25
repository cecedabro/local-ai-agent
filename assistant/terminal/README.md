# Homelab terminal

A web page with a real shell that has full rights on the homelab, made for a phone. Phase 1 of the homelab assistant
plan. The assistant is a tab next to it and cannot reach the shell.

```
phone --Tailscale--> tailscale serve (HTTPS) --127.0.0.2--> web app --> tmux --> zsh
                     sidecar in the same pod                passkey      keeps running
```

## Who gets in
All of these, for every request; the code is `terminal/app.py`, the tests are `tests/`:

1. **Tailscale.** The app listens on `127.0.0.2` in its pod, the address that the serve settings name, so the Tailscale container is the only door. `tailscale serve`
   adds who is calling; a request without that (devices with a Tailscale tag have no user) gets 403.
2. **A passkey** (Face ID), which also belongs to that one Tailscale login. It can only be added with a code from
   `terminal-passkey add`, which works once, for 10 minutes. There is no password.
3. **A session** that ends after 30 minutes without typing and always after 12 hours. The shell itself keeps running.
4. **The right page.** The terminal connection and every change must come from the app's own address, so another website
   open on the phone cannot use the session.

## The assistant, files and live tabs
`terminal/ai.py` passes questions to the agent's pod (`AGENT_URL`; empty: the tab says it is not switched on). The agent gets the
question only, never the session. Its answers are put on the page as text, never as HTML, so they cannot press buttons or type.
- **assistant:** ask, see what it looked at, "put in terminal" pastes one command without Enter.
- **card:** a change the assistant wants. The text comes straight from [hands](../hands/README.md) (`HANDS_URL`), not from the agent, and
  only this app has the key to approve (`APPROVE_KEY`). Approve, decline, or say what to change.
- **web:** switch it on and the next question starts with a web search. Without it the assistant decides by itself.
- **files:** what the assistant can read: the clones in `~/repos` (without ignored files and keys), the documentation, its own
  instructions and tools. It comes from the agent, so it does not show the rest of this pod. "edit in terminal" types the `nano` command.
- **live:** every thought, every tool it runs with its exact input, output and time. It only shows; the assistant has no shell.
- **copy, ask assistant:** sends selected terminal text along. The assistant never sees the terminal otherwise.

## Add a device
`terminal-passkey add` prints a setup code. Run it in the terminal on a device that is already signed in, or for the first one:
`kubectl -n assistant exec terminal-0 -c shell -- terminal-passkey add`. Then open the page on the new device, tap "Set up this
device" and enter the code.

## Where things are
| File | What |
|---|---|
| `terminal/app.py` | the web server: sign-in, checks on every request, the terminal connection |
| `terminal/store.py` | passkeys, setup codes and sessions in SQLite (codes and sessions only as a hash) |
| `terminal/pty_session.py` | starts tmux and passes keys and output on |
| `terminal/cli.py` | `terminal-passkey` |
| `terminal/static/` | the page: `app.js` (terminal), `ai.js`, `files.js`, `text.js` (markdown), `style.css`, the icon, and xterm.js |
| `image/`, `Dockerfile` | start script, shell and tmux settings, and the programs in the image |

## Commands in the terminal
| Command | What |
|---|---|
| `terminal-passkey add` / `list` / `remove <n>` / `logout-all` | manage devices |
| `repo-status` | clones in `~/repos` with work that is not on GitHub yet (also shown when a shell opens) |
| `tailnet-nc <host> <port>` | for `ProxyCommand` in `~/.ssh/config`: ssh to another device on the tailnet, through the Tailscale container |

`tmux` runs always. Buttons: `+win` new window, `next` next window, `copy` the last 2000 lines as selectable text. Drag to
scroll back; scroll to the bottom (or press `q`) to type again.

## Suggestions while you type
Grey text ahead of the cursor: from your own history, then `image/common-commands`, then what tab would fill in. `take`, the right
arrow or End takes all of it; `ctrl` and then the right arrow takes one word. Settings: `image/shell.zsh`; your own go in `~/.zshrc`.

## Files
`~/.kube/config` and `~/.ssh/id_ed25519` are made on first start. Programs installed with `sudo apt` are gone after the pod
restarts; add them to the `Dockerfile` to keep them.

## Work on it
`make -C assistant terminal-test`, `make -C assistant terminal-browser-test` (needs Chromium; `CHROME_BIN` picks it). `tests/dev.py` serves the page on localhost.
The image is published by commit sha on every merge to main. It is never rolled out automatically.
