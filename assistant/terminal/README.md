# Homelab terminal

A web page with a real shell that has full rights on the homelab, made for a phone. Phase 1 of the homelab assistant
plan. No AI in it, and no AI may reach it.

```
phone --Tailscale--> tailscale serve (HTTPS) --127.0.0.1--> web app --> tmux --> zsh
                     sidecar in the same pod                passkey      keeps running
```

## Who gets in
All of these, for every request; the code is `terminal/app.py`, the tests are `tests/`:

1. **Tailscale.** The app listens on `127.0.0.1` in its pod, so the Tailscale container is the only door. `tailscale serve`
   adds who is calling; a request without that (tagged devices such as the devbox, or anything else) gets 403.
2. **A passkey** (Face ID), which also belongs to that one Tailscale login. It can only be added with a code from
   `terminal-passkey add`, which works once, for 10 minutes. There is no password.
3. **A session** that ends after 30 minutes without typing and always after 12 hours. The shell itself keeps running.
4. **The right page.** The terminal connection and every change must come from the app's own address, so another website
   open on the phone cannot use the session.

## Commands in the terminal
| Command | What |
|---|---|
| `terminal-passkey add` / `list` / `remove <n>` / `logout-all` | manage devices |
| `repo-status` | clones in `~/repos` with work that is not on GitHub yet (also shown when a shell opens) |

`tmux` runs always. Buttons: `+win` new window, `next` next window, `copy` the last 2000 lines as selectable text. Drag to
scroll back; scroll to the bottom (or press `q`) to type again.

## Files
`~/.kube/config` and `~/.ssh/id_ed25519` are made on first start. Programs installed with `sudo apt` are gone after the pod
restarts; add them to the `Dockerfile` to keep them.

## Work on it
`make terminal-test`, `make terminal-browser-test` (needs Chromium). `tests/dev.py` serves the page on localhost.
The image is published by commit sha on every merge to main. It is never rolled out automatically.
