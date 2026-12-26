"""Settings for the coder chat app (SPEC §1).

Reads from the `settings` dict first, then `os.environ`, then defaults.
Booleans: ``"0"``, ``0``, ``""``, ``"false"`` are false.
"""
from __future__ import annotations
import os


def _bool(v: object) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    s = str(v)
    return s not in ("0", "", "false")


# TODO (task B11): the setting SEARXNG_URL (default "", SPEC §12.3), like ORIGIN: in __slots__ and read in __init__.
class Settings:
    __slots__ = (
        "DATA_DIR", "GATEWAY_URL", "GATEWAY_KEY", "STATUS_URL",
        "CTX_DEFAULT", "ADMIN_USER", "ADMIN_PASSWORD", "SECURE_COOKIES",
        "MODEL_LABEL", "HARDWARE_LABEL", "REPO_URL",         "WAIT_LIMIT", "RP_ID", "ORIGIN",
        "SEARXNG_URL", "VPN_SEARXNG_URL", "VPN_PROXY_URL", "DEVICE_GATE", "WEB_ADMIN", "VAULT_KEY", "BROWSER_URL", "BROWSER_VPN_URL", "BROWSER_KEY", "SEALED_ONLY", "HOME_CA",
        "IMAGES_DIR", "PICTURES_KEY",
    )

    def __init__(self, settings: dict | None = None) -> None:
        raw = settings or {}
        env = os.environ

        self.DATA_DIR = str(raw.get("DATA_DIR", env.get("DATA_DIR", "./data")))
        self.GATEWAY_URL = str(raw.get("GATEWAY_URL", env.get("GATEWAY_URL", "http://agent-status.ai-agent.svc:8080/v1")))
        self.GATEWAY_KEY = str(raw.get("GATEWAY_KEY", env.get("GATEWAY_KEY", "")))
        self.STATUS_URL = str(raw.get("STATUS_URL", env.get("STATUS_URL", "")))
        self.CTX_DEFAULT = int(raw.get("CTX_DEFAULT", env.get("CTX_DEFAULT", "32768")))
        self.ADMIN_USER = str(raw.get("ADMIN_USER", env.get("ADMIN_USER", "")))
        self.ADMIN_PASSWORD = str(raw.get("ADMIN_PASSWORD", env.get("ADMIN_PASSWORD", "")))
        self.SECURE_COOKIES = _bool(raw.get("SECURE_COOKIES", env.get("SECURE_COOKIES", "1")))
        self.MODEL_LABEL = str(raw.get("MODEL_LABEL", env.get("MODEL_LABEL", "Qwen3.6 35B-A3B · 4-bit")))
        self.HARDWARE_LABEL = str(raw.get("HARDWARE_LABEL", env.get("HARDWARE_LABEL", "running locally on an RTX 3080 Ti")))
        self.REPO_URL = str(raw.get("REPO_URL", env.get("REPO_URL", "https://github.com/cecedabro/local-ai-agent")))
        self.WAIT_LIMIT = int(raw.get("WAIT_LIMIT", env.get("WAIT_LIMIT", "120")))
        self.RP_ID = str(raw.get("RP_ID", env.get("RP_ID", "localhost")))
        self.ORIGIN = str(raw.get("ORIGIN", env.get("ORIGIN", "http://localhost:8090")))
        self.SEARXNG_URL = str(raw.get("SEARXNG_URL", env.get("SEARXNG_URL", "")))
        # webroute.py: the search server and the proxy that go through the VPN; empty = Uncensored can't use the web
        self.VPN_SEARXNG_URL = str(raw.get("VPN_SEARXNG_URL", env.get("VPN_SEARXNG_URL", "")))
        self.VPN_PROXY_URL = str(raw.get("VPN_PROXY_URL", env.get("VPN_PROXY_URL", "")))
        # SPEC §18: the gate is on unless switched off (tests, local development); the web admin is off unless on.
        self.DEVICE_GATE = _bool(raw.get("DEVICE_GATE", env.get("DEVICE_GATE", "1")))
        self.WEB_ADMIN = _bool(raw.get("WEB_ADMIN", env.get("WEB_ADMIN", "0")))
        # chat/ENCRYPTION.md: 32 random bytes as base64; empty = nothing is encrypted
        self.VAULT_KEY = str(raw.get("VAULT_KEY", env.get("VAULT_KEY", "")))
        # SPEC §21: the browser services (browser/), out from home and through the VPN, and their key; empty = no browser there
        self.BROWSER_URL = str(raw.get("BROWSER_URL", env.get("BROWSER_URL", "")))
        self.BROWSER_VPN_URL = str(raw.get("BROWSER_VPN_URL", env.get("BROWSER_VPN_URL", "")))
        self.BROWSER_KEY = str(raw.get("BROWSER_KEY", env.get("BROWSER_KEY", "")))
        # SPEC §22: the folder for encrypted pictures; empty = no images
        self.IMAGES_DIR = str(raw.get("IMAGES_DIR", env.get("IMAGES_DIR", "")))
        # SPEC §25: the key of the picture service for Claude sessions (pictures.py). Dewdrop itself does not have it
        self.PICTURES_KEY = str(raw.get("PICTURES_KEY", env.get("PICTURES_KEY", ""))).strip()
        # channel.py: refuse /api outside the sealed channel. On in the image (chat/Dockerfile); off in tests and scripts that talk to /api directly
        self.SEALED_ONLY = _bool(raw.get("SEALED_ONLY", env.get("SEALED_ONLY", "0")))
        # inside.py: the file with the homelab's own certificate authority; every address inside must then be https
        self.HOME_CA = str(raw.get("HOME_CA", env.get("HOME_CA", "")))
