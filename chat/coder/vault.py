"""Encryption of what people write, before it reaches the database (chat/ENCRYPTION.md). Human-owned (security code).

Every account has its own random 32-byte key. The database only holds that key wrapped with the server's VAULT_KEY, which
lives outside the database and its backups. From the account key every chat and file gets its own derived key.
Values look like "dv1:..." (AES-256-GCM, new nonce each time) and are bound to their user, table, column and row, so a
value moved to another place no longer opens.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "dv1:"
_B = PREFIX.encode()


class VaultError(Exception):
    """A key is missing or wrong, or a value was changed. The message never contains the value."""


def parse_key(text: str) -> bytes:
    """VAULT_KEY: 32 random bytes as base64 (`openssl rand -base64 32`)."""
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != 32:
        raise VaultError("VAULT_KEY must be 32 random bytes as base64")
    return raw


def _derive(key: bytes, info: str) -> bytes:
    return HKDF(algorithm=SHA256(), length=32, salt=b"dewdrop/v1", info=info.encode()).derive(key)


def _aad(*parts: Any) -> bytes:
    return json.dumps(["dewdrop/v1", *map(str, parts)], ensure_ascii=True, separators=(",", ":")).encode()


def is_sealed(value: Any) -> bool:
    return value.startswith(PREFIX) if isinstance(value, str) else isinstance(value, bytes) and value.startswith(_B)


def _seal(key: bytes, data: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, aad)


def _open(key: bytes, box: bytes, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(box[:12], box[12:], aad)
    except (InvalidTag, ValueError):
        raise VaultError("a stored value does not open with this key") from None


class Vault:
    def __init__(self, master: str) -> None:
        self._wrap = _derive(parse_key(master), "wrap account keys")

    def new_wrapped_key(self, username: str) -> bytes:
        return _seal(self._wrap, os.urandom(32), _aad("account_keys", username))

    def unwrap(self, username: str, wrapped: bytes) -> bytes:
        return _open(self._wrap, bytes(wrapped), _aad("account_keys", username))


def seal(account_key: bytes, username: str, scope: str, place: str, row: Any, value: Any) -> Any:
    """`value` (text or bytes; None stays None) encrypted. scope: "chat:7", "file:3" or "account"; place: "messages.content"."""
    if value is None:
        return None
    data = value.encode() if isinstance(value, str) else bytes(value)
    box = _seal(_derive(account_key, scope), data, _aad(username, scope, place, row))
    return PREFIX + base64.b64encode(box).decode() if isinstance(value, str) else _B + box


def unseal(account_key: bytes, username: str, scope: str, place: str, row: Any, value: Any) -> Any:
    """The opposite of seal. A value from before encryption comes back as it is."""
    if not is_sealed(value):
        return value
    try:
        box = base64.b64decode(value[len(PREFIX):], validate=True) if isinstance(value, str) else value[len(_B):]
    except (binascii.Error, ValueError):
        raise VaultError("a stored value is damaged") from None
    data = _open(_derive(account_key, scope), box, _aad(username, scope, place, row))
    return data.decode() if isinstance(value, str) else data
