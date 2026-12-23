# Reader: the assistant's looking tools

A small service with 14 fixed tools that only read. The local model picks a tool; this service checks the choice, runs it and
returns short plain text. It changes nothing and has no tool that can.

- `GET /tools`: the list for the model. `POST /call {"name": ..., "arguments": {...}}`: one answer, `{"ok": ..., "text": ...}`.
- **Cluster:** `cluster_status`, `why_is_down`, `app_logs`, `recent_changes`, `storage_status`, `backup_status`
- **Downloads:** `download_status`, `torrent_details`, `find_movie_releases`, `find_episode_releases`
- **Repos:** `find_incident`, `list_files`, `search_files`, `read_file`

## Rules
- Radarr, Sonarr and qBittorrent have no read-only keys. `media.py` is the lock: a short list of addresses, GET only (plus
  qBittorrent's own login). The model never sees a key.
- Why a torrent is slow, and which release is better, is decided by plain code in `torrents.py`, not by the model.
- Apps come from a fixed list in `cluster.py`. The logs of Ruilingen stay closed.
- Files: only what git tracks or would track. Ignored files, `.git`, keys, `.env` and links are closed.
- Text from logs, torrents and files is data. Control characters and obvious secrets are removed. That last part is a safety
  net and will not catch every secret.
- Releases are searched by asking Radarr or Sonarr, which asks the indexers. That is the one tool that is seen outside.

## Settings
`RADARR_API_KEY`, `SONARR_API_KEY`, `QBITTORRENT_USER`, `QBITTORRENT_PASSWORD`, `REPOS` (default `/repos`, mounted read-only),
and `*_URL` when an address differs. In the cluster it uses its own read-only account, without access to Secrets.

`make reader-test` runs the tests against pretend servers.
