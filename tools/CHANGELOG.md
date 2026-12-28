# Change log of the shared tools

Newest first. Every change here reaches both Dewdrop and the homelab assistant.

## 2026-12-28
- New: `picture_search` (always with the strictest filter) and `fetch_picture`, for Dewdrop's pictures from the web. `web_search` works as before.

## 2026-12-25
- New: `names.py` with `by_name`, the address check for the way through the VPN. It came from Dewdrop, whose browser now uses it too.
- `check_boundaries.py` also keeps Dewdrop's browser apart.
- `fetch_page` also reads news feeds, CSV and JSON, and PDFs when the caller gives a `read_pdf` function (Dewdrop does, the assistant not).
  A cookie question or an empty page is now an error that says so.
- New in `pubmed.py`: `pubmed_id` and `pubmed_page`, the article behind a PubMed link, from NCBI's own service.
- New folder. `web_search`, `fetch_page` and the PubMed functions came from Dewdrop's `chat/coder/tools.py`. The assistant had its
  own copy of the first two; that copy is gone.
- `fetch_page` has two new options that the assistant uses: `https_only` and `user_agent`. Dewdrop works as before.
- The long PubMed functions were split into smaller ones, without a change in what they return.
- New: `check_boundaries.py`, which keeps the two programs from using each other's code.
