"""Settings from the environment. ORIGIN is the one address the app answers to."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


@dataclass
class Settings:
    """Everything that can differ between the cluster and a test."""

    origin: str
    db_path: Path
    idle_seconds: int = 30 * 60  # no typing for this long: Face ID again
    max_seconds: int = 12 * 3600  # and always after this long
    require_tailscale: bool = True  # off only in tests: needs the header `tailscale serve` adds
    agent_url: str = ""  # the AI tab's agent; empty: the tab says it is not switched on
    hands_url: str = ""  # where the cards are approved; the agent cannot reach this address
    approve_key: str = ""
    command: list[str] = field(default_factory=lambda: ["tmux", "new-session", "-A", "-s", "main"])
    capture: list[str] = field(default_factory=lambda: ["tmux", "capture-pane", "-p", "-J", "-S", "-2000", "-t", "main"])

    @property
    def rp_id(self) -> str:
        """The name that passkeys belong to: the host without a port."""
        return urlsplit(self.origin).hostname or ""

    @property
    def host(self) -> str:
        return urlsplit(self.origin).netloc

    @property
    def secure(self) -> bool:
        return self.origin.startswith("https://")

    @classmethod
    def from_env(cls) -> "Settings":
        """The settings in the cluster. Only https, because a passkey does not work without it."""
        origin = os.environ["ORIGIN"].rstrip("/")
        if not origin.startswith("https://"):
            raise SystemExit("ORIGIN must be https://...")
        return cls(
            origin=origin,
            db_path=db_path(),
            agent_url=os.environ.get("AGENT_URL", "").rstrip("/"),
            hands_url=os.environ.get("HANDS_URL", "").rstrip("/"),
            approve_key=os.environ.get("APPROVE_KEY", ""),
        )


def db_path() -> Path:
    return Path(os.environ.get("TERMINAL_DB", str(Path.home() / ".terminal" / "terminal.db")))
