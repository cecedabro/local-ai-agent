"""Plain rules about torrents: why one is slow, and which release is better. No network, so every case has a test."""

from __future__ import annotations

import re
from datetime import datetime

STOPPED = {"stoppedDL", "pausedDL"}
DONE = {"uploading", "stalledUP", "queuedUP", "forcedUP", "stoppedUP", "pausedUP", "checkingUP"}
SLOW = 200_000  # bytes per second
QUALITY = ["2160p", "1080p", "720p", "480p"]


def size(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def speed(n: float) -> str:
    return f"{n / 1e6:.1f} MB/s" if n >= 1e6 else f"{n / 1e3:.0f} kB/s"


def age(seconds: float) -> str:
    """A time in one unit: "3 days", "5 hours"."""
    for step, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 2 * step:
            return f"{int(seconds // step)} {name}"
    return f"{max(0, int(seconds))} seconds"


def diagnose(t: dict, transfer: dict, now: float, tunnel: float | None = None) -> tuple[str, bool]:
    """(why it is slow or stuck, would another release help). t and transfer are qBittorrent's own fields, tunnel is the
    traffic coming in through the VPN in bytes per second (None: not known)."""
    state, down = t.get("state", ""), t.get("dlspeed", 0)
    linked, swarm = t.get("num_seeds", 0), t.get("num_complete", -1)
    copies = t.get("availability", -1)
    running = now - t.get("added_on", now)
    if state in DONE or t.get("progress", 0) >= 1:
        return "finished", False
    if state == "missingFiles":
        return "its files are missing on the disk", False
    if state == "error":
        return "qBittorrent reports an error for it; check the disk and qBittorrent's log", False
    if state in STOPPED:
        return "it is paused", False
    if state.startswith("checking") or state in ("moving", "allocating"):
        return "qBittorrent is checking or moving its files", False
    if state == "queuedDL":
        return "it waits in line until other downloads finish", False
    if transfer.get("connection_status") == "disconnected":
        return "qBittorrent has no connection at all, so every torrent stands still; look at the VPN, not at this torrent", False
    if down >= SLOW:
        return "it is downloading normally", False
    if tunnel is not None and tunnel < 1000 and transfer.get("dl_info_speed", 0) < 1000 and running > 900:
        return (
            "no traffic comes in through the VPN at all, so qBittorrent itself is probably stuck (this happened before; "
            "a restart of its pod helped)",
            False,
        )
    if running < 300:
        return "it started less than 5 minutes ago; give it a moment", False
    limits = [n for n in (t.get("dl_limit", 0), transfer.get("dl_rate_limit", 0)) if n > 0]
    if limits and down >= 0.8 * min(limits):
        return f"it is held back by a speed limit of {speed(min(limits))}", False
    if swarm == 0 and linked == 0:
        if 0 <= copies < 1:
            return f"nobody is sharing the whole file: 0 seeders, and only {copies:.0%} of it can be found", True
        return "it has no seeders", True
    if state in ("metaDL", "forcedMetaDL"):
        return "it cannot even get the list of files, because no other user answers", True
    if linked == 0 and swarm > 0:
        return f"{swarm} seeders are listed, but none can be reached", True
    total = transfer.get("dl_info_speed", 0)
    if total > 5 * SLOW and total > 4 * down:
        return f"other downloads use the bandwidth ({speed(total)} in total)", False
    if linked < 5:
        return f"only {linked} seeders are connected" + (f" of {swarm} listed" if swarm > linked else ""), True
    return f"{linked} seeders are connected but send little; if every torrent is slow, look at the VPN", False


def describe(t: dict, transfer: dict, now: float, tunnel: float | None = None) -> str:
    """One torrent as text for the model, with the verdict of diagnose()."""
    why, other = diagnose(t, transfer, now, tunnel)
    swarm = t.get("num_complete", -1)
    eta = t.get("eta", 8640000)
    parts = [
        f"{t.get('progress', 0):.0%} of {size(t.get('size', 0))}",
        speed(t.get("dlspeed", 0)),
        f"seeders: {t.get('num_seeds', 0)} connected, {swarm if swarm >= 0 else 'unknown'} listed",
        f"downloaders: {t.get('num_leechs', 0)} connected",
        f"added {age(now - t.get('added_on', now))} ago",
    ]
    if 0 < eta < 8640000:
        parts.append(f"{age(eta)} left")
    return f"{t.get('name', '?')[:120]}\n  {'; '.join(parts)}\n  why: {why}\n  another release would help: {'yes' if other else 'no'}"


def words(text: str) -> list[str]:
    """The plain words of a title. "Schindler's" and "Schindlers" are the same."""
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))


def match(wanted: str, items: list[dict], *keys: str) -> list[dict]:
    """The items whose name has all wanted words; an exact name wins from longer ones ("Dune" is not "Dune Part Two")."""
    want = words(wanted)
    exact = [i for i in items if want and any(words(str(i.get(k, ""))) == want for k in keys)]
    return exact or [i for i in items if want and set(want) <= set(words(" ".join(str(i.get(k, "")) for k in keys)))]


def rank(releases: list[dict], quality: str = "", max_gb: int = 0) -> list[dict]:
    """Best first: allowed by Radarr or Sonarr, then healthy enough to download, then quality, then the smaller file."""

    def fits(r: dict) -> bool:
        return (
            r.get("protocol") == "torrent"
            and (r.get("seeders") or 0) > 0
            and (not max_gb or r.get("size", 0) <= max_gb * 1e9)
            and (not quality or quality in name(r))
        )

    def name(r: dict) -> str:
        return r.get("quality", {}).get("quality", {}).get("name", "")

    def key(r: dict) -> tuple:
        seeds = r.get("seeders") or 0
        level = next((n for n, q in enumerate(QUALITY) if q in name(r)), len(QUALITY))
        return (bool(r.get("rejected")), 0 if seeds >= 20 else 1 if seeds >= 5 else 2, level, r.get("size", 0))

    return sorted((r for r in releases if fits(r)), key=key)


def same_release(r: dict, name: str, code: str) -> bool:
    """Is this release the torrent with that name or that code (hash)? Many indexers leave the code out, so the name counts too."""
    return (
        bool(name)
        and str(r.get("title", "")).strip().lower() == name.strip().lower()
        or bool(code)
        and str(r.get("infoHash") or "").lower() == code.lower()
    )


def describe_release(n: int, r: dict, current: bool = False) -> str:
    """One release as text for the model. current: this is the one that is downloading now."""
    langs = ", ".join(x.get("name", "") for x in r.get("languages", [])[:3]) or "unknown"
    text = (
        f"{n}. {r.get('title', '?')[:140]}\n  {r.get('quality', {}).get('quality', {}).get('name', '?')}; {size(r.get('size', 0))}; "
        f"{r.get('seeders') or 0} seeders, {r.get('leechers') or 0} downloaders; language {langs}; "
        f"{int(r.get('ageHours', 0) // 24)} days old; from {r.get('indexer', '?')[:40]}"
    )
    if current:
        return text + "\n  THIS IS THE ONE THAT IS DOWNLOADING NOW, so it is not an alternative"
    if r.get("rejected"):
        text += "\n  would be refused: " + "; ".join(str(x) for x in r.get("rejections", [])[:3])[:300]
    return text


def ago_seconds(stamp: str, now: float) -> float:
    """How long ago a time such as 2026-12-24T10:00:00Z was."""
    return now - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def ago(stamp: str | None, now: float) -> str:
    return age(ago_seconds(stamp, now)) + " ago" if stamp else "never"
