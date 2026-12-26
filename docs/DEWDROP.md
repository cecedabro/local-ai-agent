# How Dewdrop works

Dewdrop (`chat/`, live at dewdrop.cedricschippers.dev) is the public chat app on top of the home GPU. It is invite
only, runs in its own pod in the homelab (namespace `dewdrop`), and reaches the model through the status service's
`/v1` gateway. The exact rules are in `chat/SPEC.md`; this page explains how the pieces fit. Clear Source, the
research profile, has its own page: `docs/CLEAR-SOURCE.md`.

## The pieces

| File | What it does |
|---|---|
| `chat/coder/app.py` | FastAPI app: pages, the JSON API, sessions, the security headers (CSP, `X-Coder` CSRF header) |
| `chat/coder/auth.py`, `passkeys.py` | Passwords (argon2, rate-limited login), invites, passkeys (WebAuthn) |
| `chat/coder/gate.py`, `cli.py` | The gate (device cookies, invite and device links, the locked page) and the admin commands |
| `chat/coder/db.py` | SQLite on the pod's volume: users, sessions, chats, folders, messages, files, profile settings, sources |
| `chat/coder/answer.py` | One answer: builds the messages, streams from the gateway, runs tools, stores the result |
| `chat/coder/gateway.py` | Talks to `<status>/v1/chat/completions`: streaming, tool calls (also when Qwen writes them as text), busy/retry |
| `chat/coder/context.py` | The context window: counts tokens, summarises older messages at 75 % ("compressing") |
| `chat/coder/channel.py`, `inside.py`, `static/js/tunnel.js` | Encryption on the way: past Cloudflare, and inside the homelab (`chat/ENCRYPTION.md`, SPEC §24) |
| `chat/coder/vault.py`, `lock.py` | Encryption of everything people write, and the passkey lock (`chat/ENCRYPTION.md`) |
| `chat/coder/profiles.py` | The three profiles (General, Clear Source, Uncensored), their sources and settings, the system prompt |
| `chat/coder/tools.py` | Which tools a profile offers |
| `chat/coder/openable.py` | Which pages the model may open: links you typed, search results, the profile's own sites |
| `chat/coder/pdfread.py` | Text out of a PDF from the web, in a separate process with little memory and time |
| `tools/webtools/` | Shared with the homelab assistant: web search (self-hosted SearXNG), opening pages safely, PubMed, MeSH, PubMed Central |
| `chat/coder/browse.py`, `browser/` | The browser the model can use: tools, questions to you, logins (SPEC §21); Chromium runs in a pod of its own ([README](../browser/README.md)) |
| `chat/coder/images.py`, `imagegen/studio/` | The Images page (SPEC §22): the rules on what may be made, models and styles, encrypted pictures ([README](../imagegen/README.md)) |
| `chat/coder/webroute.py` | Which way web requests go: Uncensored through the VPN or not at all, the rest the normal way |
| `chat/coder/research.py`, `verify.py` | Clear Source's research flow and the quote checker |
| `chat/coder/files.py` | Files in and out (SPEC §16) |
| `chat/static/js/stream.js` | The live answer: steady typing, the dewdrop orb and its phases, the research trail, sources |
| `chat/static/js/app.js` | The chat page: sidebar, folders, sending, stop, files |
| `chat/static/css/` | The look (Aero / Liquid Glass, Blossom theme); human-owned, design history in `docs/design/` |

## A message, step by step

1. The browser posts `POST /api/chats/<id>/messages` with the session cookie and the `X-Coder` header. Attached
   files are uploaded first (`POST /api/files`); their text is added to the message.
2. `answer.run_answer` checks the context: past 75 % of the model's window it first summarises older messages.
3. The profile decides what happens next:
   - **General**: the model gets the system prompt, the chat and the tools that are switched on (web search, open a
     page, the profile's websites, PubMed). It may call tools up to 4 rounds; each call shows as a step in the trail
     and its results become numbered sources `[n]`.
   - **Clear Source**: the app runs the research itself (`research.run_evidence`); the model only plans, reads and
     writes. See `docs/CLEAR-SOURCE.md`.
   - **Uncensored**: works like General, with another model that is swapped in on the PC first (a loading bar shows it), and
     with the web only through the VPN. A separate right.
4. The answer streams back as server-sent events: `phase` (reading, thinking, searching, writing…), `thinking`,
   `trail`, `delta` (text), `verify` (Clear Source's check) and finally `done` (tokens, speed, sources, context).
5. The page writes the text at a steady pace and the orb shows the phase: clouds while thinking, radar while
   searching, lines while reading, water filling while writing.
6. The answer, its sources, trail and check are encrypted and stored with the message, so a reload shows the same thing.

## The model and the GPU

There is one GPU (RTX 3080 Ti) running Qwen3.6-35B-A3B as `coder` (or the model of Uncensored in its
place), and it handles one request at a time. The
gateway puts chat in the *interactive* lane, ahead of agent loops, but it cannot interrupt a request that is already
running. So:

- With nothing else running, answers start within seconds (a sleeping PC first needs ~2 minutes to wake and load).
- While an agent loop runs, every chat request waits for the agent's current request to finish (often 10–60 s). A
  General answer makes 1–3 requests, so it feels a bit slow. A Clear Source answer makes ~10 (plan, one read per
  source, maybe a second round, the answer), so it can take several minutes. It is not stuck; it is queueing.

## Accounts and safety

- Invite links only (SPEC §18): without a device cookie every address shows the same "this page is private" page,
  so the sign-in page is not even visible. An invite link (made in the pod, see below) lets one person create an
  account, sets their own password, and makes that browser a device; they can add a passkey. An existing user's new
  phone gets a one-time device link, then signs in as usual. Revoking a device locks that browser out.
- Admin, in the pod (not on the public site):
  `kubectl --context homelab -n dewdrop exec deploy/dewdrop -- python -m coder.cli invite-create --rights chat --note "who"`
  prints the link to send. Also `invite-list`, `user-list`, `device-list`, `device-revoke ID`, `device-link NAME`.
- Rights per user: `chat`, `evidence` (Clear Source), `uncensored` and `browser` (not included in `admin`), `admin`.
- Everything people write is encrypted with a key per account, which is itself encrypted with the server's master key (`VAULT_KEY`,
  in OpenBao). With the passkey lock on, that is not enough: the person's passkey (or recovery code) is needed too. The model has to
  read a message to answer it, so this is **not** end-to-end encryption. What is and isn't protected: `chat/ENCRYPTION.md`.
- On the way it is encrypted too: everything under `/api` is sealed between the browser and Dewdrop, so Cloudflare can't read it, and every hop inside the
  homelab is TLS. Cloudflare still sees when, how much, usernames and cookies, and could change the page's code.
- Every write needs the `X-Coder` header (CSRF); the CSP allows only the app's own scripts and styles.
- Fetching web pages for the model goes through `tools.fetch_page`: public addresses only (no LAN, no cluster),
  size and time limits, bot-check pages are refused.
- The model cannot make up an address to open (`openable.py`). Otherwise a web page with hidden orders could make it put your
  chat in an address and so send it away. Web text is also marked for the model as information, not orders.
- In the browser the code decides what needs your yes, not the model, and the model never gets passwords. Your logins are stored encrypted.
- Downloads are always attachments with `nosniff` and a sandboxing CSP.

## Deploying

Merge to main → CI runs `make chat-test` and the browser tests → image `chat-vX.Y.Z` → Flux rolls the `dewdrop`
pod in a few minutes. A merge whose tests fail builds nothing, so the live app stays on the last good version.
