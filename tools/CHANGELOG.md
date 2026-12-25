# Change log of the shared tools

Newest first. Every change here reaches both Dewdrop and the homelab assistant.

## 2026-12-25
- New folder. `web_search`, `fetch_page` and the PubMed functions came from Dewdrop's `chat/coder/tools.py`. The assistant had its
  own copy of the first two; that copy is gone.
- `fetch_page` has two new options that the assistant uses: `https_only` and `user_agent`. Dewdrop works as before.
- The long PubMed functions were split into smaller ones, without a change in what they return.
- New: `check_boundaries.py`, which keeps the two programs from using each other's code.
