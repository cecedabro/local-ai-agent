# Coder (the chat app)

The public-facing chat interface for the local LLM agent. It lives in `chat/`, runs as its own
pod on k3s, and talks to the model only through the status service's gateway (`/v1`).

Stack: FastAPI, Jinja2, httpx, SQLite. Package list is in `chat/requirements.txt`.

Spec: `chat/SPEC.md`. Tests: `make chat-test` (all) or `make chat-test K="<pytest expr>"`;
JS stream tests: `node --test chat/tests/js/stream.test.mjs`.

## Running locally

1. Install the dependencies into a virtualenv:

   ```
   python3 -m venv chat/.venv
   chat/.venv/bin/pip install -r chat/requirements.txt
   ```

2. Run the server (uses `./data` for the SQLite database by default):

   ```
   PYTHONPATH=chat:tools chat/.venv/bin/uvicorn coder.app:create_app \
       --app-dir chat --factory --reload \
       --port 8080
   ```

3. Set the environment variables the app needs. The minimum useful config:

   | Variable | Example | Purpose |
   |---|---|---|
   | `GATEWAY_URL` | `http://localhost:8081/v1` | Status service gateway URL |
   | `GATEWAY_KEY` | `sk-...` | Bearer token for the gateway |
   | `ADMIN_USER` | `admin` | Initial admin username |
   | `ADMIN_PASSWORD` | `...` | Initial admin password |
   | `SECURE_COOKIES` | `0` | Drop the `Secure` flag for local http |

   Example with env vars:

   ```
   GATEWAY_KEY=sk-xxx ADMIN_USER=admin ADMIN_PASSWORD=secret SECURE_COOKIES=0 \
     PYTHONPATH=chat:tools chat/.venv/bin/uvicorn coder.app:create_app \
     --app-dir chat --factory --reload --port 8080
   ```

4. Open `http://localhost:8080` in a browser. The gate (SPEC §18) shows "this page is private" until the browser
   has a device: make one with `DATA_DIR=... ORIGIN=http://localhost:8080 python -m coder.cli device-link admin`
   (from `chat/`) and open the printed link, then sign in with the admin env vars above. Or run with
   `DEVICE_GATE=0` (and `WEB_ADMIN=1` for the old `/admin` page) to skip the gate locally.

5. The chat app runs behind Cloudflare Tunnel in production (public-facing) and behind Tailscale
    for the status page. Locally both are on `localhost`.

## Profiles and sources

The profiles page (`/profiles`, also reachable from the profile menu) lets you set instructions,
toggle web on/off, and manage source cards: PubMed sources with type/year/human/language filters,
websites, and uploaded documents (up to 5 MB). Each source can include a note that appears in the
context. The context bar at the top keeps the active profile under half its budget. Answers with
web or source lookups display numbered source cards below the response. Web search requires the
`SEARXNG_URL` setting (points to the private SearXNG instance in the cluster); when empty the web
tools return an error. The Uncensored profile searches and reads only through the VPN (`VPN_SEARXNG_URL`
and `VPN_PROXY_URL`); when one is empty, that profile can't use the web.

## How it fits together

The chat app is one of several services in the local-ai-agent stack:

- **Status service** (`status/`) — exposes the model's state, job queue, and an OpenAI-compatible
  gateway (`/v1`). The chat app sends every completion through this gateway.
- **Chat app** (`chat/`) — the web UI where users interact with the model. Handles authentication,
  chat management, streaming SSE responses, file uploads, and context compression.
- **Agent loop** (`harness/`) — runs autonomous coding tasks on repos, taking leases from the
  status service. Chat requests go before agent work in the gateway queue.

The data flow for a chat message:

1. The browser sends `POST /api/chats/{id}/messages` with the user text.
2. The app stores the user message in SQLite, then streams an SSE response back to the browser.
3. The app forwards the request (system prompt + chat context + new message) to the status
   service's `/v1/chat/completions` endpoint, authenticated with `GATEWAY_KEY`.
4. The status service sends the request to llama-server on the PC; responses stream back as SSE.
5. The app parses the SSE events (reasoning, content, usage), yields them to the browser,
   and stores the completed assistant message when done.

## Passkeys

Sign in with Face ID, Touch ID or a phone instead of typing your password.
Your password keeps working as a backup. Add one on your account page
(`/account`, right after accepting an invite). In production, passkeys only
work on the exact `RP_ID` + `ORIGIN` pair (e.g. `RP_ID=dewdrop.cedricschippers.dev`,
`ORIGIN=https://dewdrop.cedricschippers.dev`).

## Round 2

Round 2 adds a "Reading your message…" shimmer at the top of every stream so you know the app
is working. A **Stop** button ends a reply mid-stream, and the partial answer is saved so nothing
is lost. You can organise chats into folders via the ⋯ menu or by dragging a chat onto a folder.
Code blocks are syntax-coloured and include Copy and Download buttons (the model puts the file name
on the fence line). If you scroll away while a reply is still writing, the page pins your position
and "↓ Latest" brings you back when it catches up.

## Clear Source v2

The Clear Source profile does research by the app before answering. A `chat/coder/research.py`
pipeline plans searches, gathers sources (PubMed, sites, web), reads pages, and then asks the
model to answer **only** from those sources. Every answer is checked by `chat/coder/verify.py`
which verifies that quotes appear in their cited sources and flags uncited factual sentences.
The verification report is stored with the message and displayed in the UI with pass/fail
indicators per quote.

For every profile, the app now tracks thinking (reasoning chunks) and a trail of research
steps. Thinking appears as a collapsible "Thought for N s" block; the trail shows searches,
reads, and tool calls with links to the original sources.

## Clear Source, rounds 2 and 3

Round 2 adds MeSH terms to PubMed searches (validated against PubMed's MeSH database), Dutch
guideline default website cards (richtlijnendatabase.nl, farmacotherapeutischkompas.nl, rivm.nl,
and others), and study-type ordering: guidelines first, then meta-analyses, RCTs, and other
evidence. Round 3 introduces the research flow — the app plans searches, gathers sources, then
calls `read_one` on each candidate to extract verified, word-for-word quotes via `parse_quotes`
and `verify.find_quote`. If fewer than MIN_USED sources survive, a follow-up round tries new
queries. The answer is written from passages only, checked against full texts by `verify.check`,
and sources are ordered by study strength.

## Files in and out

Files go both ways: you attach PDF, Word, Excel, HTML or text files to a message, and the
model can make a file for you (Markdown, text, CSV, HTML, Word, Excel or PDF). Uploads are
handled by `chat/coder/files.py` — `read_upload` parses PDFs (pypdf), DOCX (zip + xml.etree),
XLSX (openpyxl), HTML and text; the model creates files via the `make_file` tool which calls
`render` to produce the right format. Every answer can also be exported as a downloadable file
through `GET /api/messages/<id>/export`. On the page, uploaded files appear as chips in the
composer, files the model makes appear as download cards, and every answer has a Download
button with export links for Markdown, Word, PDF and HTML.
