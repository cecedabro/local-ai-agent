# Change log of Dewdrop

Newest first. This file starts on 2026-12-25; for earlier changes see `git log -- chat` and [docs/STATUS.md](../docs/STATUS.md).

## 2026-12-25
- The web and PubMed functions moved from `coder/tools.py` to the shared [`tools/webtools/`](../tools/README.md). Nothing changes
  for users. `coder/tools.py` keeps what is Dewdrop's own: which tools a profile offers and what the page shows about them.
- A change of the root `Makefile` no longer releases a new version. A change of `tools/webtools/` does.
