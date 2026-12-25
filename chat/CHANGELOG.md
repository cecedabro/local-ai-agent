# Change log of Dewdrop

Newest first. This file starts on 2026-12-25; for earlier changes see `git log -- chat` and [docs/STATUS.md](../docs/STATUS.md).

## 2026-12-25
- **A browser that Dewdrop can use** (SPEC §21): it opens sites, searches and clicks while you watch, and you take over to log in. New sites and
  everything that could change something are asked first. For General and Uncensored, apart from each other. Needs the right `browser` and the
  service in [`browser/`](../browser/README.md); until that runs nothing changes.
- **A web page can no longer trick the model into sending your chat away.** It opens only links you typed, search results and the
  profile's own sites (`coder/openable.py`, SPEC §12.3).
- Opens more: PDFs, news feeds, CSV and JSON, and PubMed articles. When a page can't be read, the answer knows why.
- **Lock your chats with your passkey** (Settings, off until you switch it on): your stored chats then open only with your passkey
  and the server's key together. With a recovery code. Locks itself after 15 minutes without use. (`ENCRYPTION.md`)
- Uncensored searches the web and opens pages through the VPN, or not at all (`coder/webroute.py`, SPEC §12.3). General and
  Clear Source go the normal way.
- The web and PubMed functions moved from `coder/tools.py` to the shared [`tools/webtools/`](../tools/README.md). Nothing changes
  for users. `coder/tools.py` keeps what is Dewdrop's own: which tools a profile offers and what the page shows about them.
- A change of the root `Makefile` no longer releases a new version. A change of `tools/webtools/` does.
