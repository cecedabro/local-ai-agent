# Hands: what the assistant may change

Every change is a card first. The owner sees what will happen and presses approve, declines, or says what to change.

| Tool | What it does after approve |
|---|---|
| `restart_app` | deletes the app's pods (a fixed list; no databases, nothing of Ruilingen) and waits until it runs again |
| `download_release` | gives one release to Radarr or Sonarr |
| `replace_stuck_download` | tries up to 3 other releases for one title, within the size on the card |
| `remove_torrent` | removes one torrent |
| `add_torrent` | adds the magnet link that the owner typed |

## Why the assistant cannot approve its own card
- **Two doors.** Port 8080 is for the agent: propose, read the state, take back. Port 8081 is for the terminal app: see the
  cards and decide. A NetworkPolicy lets each of them reach only its own port.
- **A key.** Port 8081 also asks for `APPROVE_KEY` (at least 32 characters; without one nobody can approve). Only the terminal
  app has it, and that app asks for the owner's passkey.
- **The card is written by code** from what it looks up at that moment. The model's reason is shown apart, as its own words.
- **Once, and for 5 minutes.** One card at a time. What was running when the pod stopped is never run again.
- **Only what the card said.** The names, ids and size limit on the card are the ones that are used.

It has no internet: qBittorrent downloads, behind its own VPN.

## Settings
`APPROVE_KEY`, `HANDS_DB` (default `/data/hands.db`), and the Radarr, Sonarr and qBittorrent settings of the
[reader](../reader/README.md), whose code it shares. `make -C assistant hands-test` runs the tests against pretend servers.

## Where things are
| File | What |
|---|---|
| `hands/app.py` | the two doors and the list of actions |
| `hands/cards.py` | the life of a card, from waiting to done, in SQLite |
| `hands/actions.py` | for each action a `plan_…` (writes the card, changes nothing) and a `run_…` (does it after approval) |
