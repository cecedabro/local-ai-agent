# Reader: the assistant's looking tools

A small service with 16 fixed tools that only read. The local model picks a tool; this service checks the choice, runs it and
returns short plain text. It changes nothing and has no tool that can.

- `GET /tools`: the list for the model. `POST /call {"name": ..., "arguments": {...}}`: one answer, `{"ok": ..., "text": ...}`.
- **Cluster:** `cluster_status`, `why_is_down`, `app_commands`, `app_logs`, `recent_changes`, `storage_status`, `backup_status`
- **Downloads:** `download_status`, `torrent_details`, `find_movie_releases`, `find_episode_releases`
- **Documentation:** `search_docs` (offline, see below)
- **Repos:** `find_incident`, `list_files`, `search_files`, `read_file`

- `GET /browse?path=`: one folder or file for the owner's files tab (`files.py`): the repos and the documentation, with the same locks.

## Rules
- Radarr, Sonarr and qBittorrent have no read-only keys. `media.py` is the lock: a short list of addresses, GET only (plus
  qBittorrent's own login). The model never sees a key.
- Why a torrent is slow, and which release is better, is decided by plain code in `torrents.py`, not by the model.
- Apps come from a fixed list in `cluster.py`. The logs of Ruilingen stay closed.
- Files: only what git tracks or would track. Ignored files, `.git`, keys, `.env` and links are closed.
- Text from logs, torrents and files is data. Control characters and obvious secrets are removed. That last part is a safety
  net and will not catch every secret.
- Releases are searched by asking Radarr or Sonarr, which asks the indexers. That is the one tool that is seen outside.

## Documentation inside the image
`build_docs.py` puts these in one SQLite file, `/docs/docs.db`, when the image is built. The commits are pinned in the `Dockerfile`.

| Part | From | Licence |
|---|---|---|
| Kubernetes | kubernetes/website, the branch of the cluster's version | CC BY 4.0 |
| k3s | k3s-io/docs | CC BY 4.0 |
| Linux examples | tldr-pages/tldr, only for commands with a manual page here and a short list | CC BY 4.0 |
| Linux manual pages | the Debian 12 packages, listed in the `Dockerfile` | each package's own |

The texts are cut into pieces; every answer names its source and links to the original page.

## The same image as "web"
With `ROLE=web` it has only `web_search` (through the homelab's own SearXNG) and `read_page`. That one runs in its own pod, with
internet and without keys, cluster account or repos. It opens only pages a search found, over HTTPS, at public addresses.

## Settings
`RADARR_API_KEY`, `SONARR_API_KEY`, `QBITTORRENT_USER`, `QBITTORRENT_PASSWORD`, `DOCS`, `REPOS` (default `/repos`, mounted read-only),
and `*_URL` when an address differs. In the cluster it uses its own read-only account, without access to Secrets.

`make -C assistant reader-test` runs the tests against pretend servers.

## Where things are
| File | What |
|---|---|
| `reader/app.py` | the list of tools with their descriptions, and the web service around it |
| `reader/registry.py` | what a tool is, the check of its arguments, and the cleaning of its text |
| `reader/cluster.py`, `media.py`, `repos.py`, `docs.py`, `web.py` | the tools, by subject |
| `reader/torrents.py` | the rules for torrents: why one is slow, which release is better |
| `reader/files.py` | the files tab |
| `build_docs.py` | makes the documentation database when the image is built |

The search and the opening of pages come from the shared [`tools/webtools`](../../tools/README.md).
