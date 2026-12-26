"""Images on disk, encrypted before they get there. Human-owned (security code).

One image = one random name, one random 256-bit key, and files next to each other: the image (or video) and its thumbnail. The key is not here: Dewdrop keeps it in
its database, encrypted with the account's key (VAULT_KEY from OpenBao + the owner's passkey, chat/ENCRYPTION.md). AES-256-GCM, the format of
chat/coder/vault.py: nonce 12 + ciphertext + tag 16. Account, file name and part are bound in, so a file that was swapped does not open.
Another place to keep the files (S3) means another class with these four functions."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PARTS = ("image", "video", "thumb")          # an image or a video, and its small picture
_NAME = re.compile(r"[0-9a-f]{32}")


class Damaged(Exception):
    """The file is gone, or is not what was stored. Never says what was in it."""


class Store:
    def __init__(self, folder: str) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str, part: str) -> Path:
        if not _NAME.fullmatch(name) or part not in PARTS:
            raise Damaged("no such file")
        return self.folder / f"{name}.{part}"

    @staticmethod
    def _bound(username: str, name: str, part: str) -> bytes:
        return json.dumps(["dewdrop/v1", "image file", username, name, part], ensure_ascii=False, separators=(",", ":")).encode()

    def save(self, username: str, parts: dict[str, bytes]) -> tuple[str, bytes]:
        """(name, key) of the new image. All parts are written, or none."""
        name, key = os.urandom(16).hex(), AESGCM.generate_key(256)
        try:
            for part, data in parts.items():
                nonce = os.urandom(12)
                with open(self._path(name, part), "xb") as f:
                    f.write(nonce + AESGCM(key).encrypt(nonce, data, self._bound(username, name, part)))
        except BaseException:
            self.delete(name)
            raise
        return name, key

    def open(self, username: str, name: str, key: bytes, part: str = "image") -> bytes:
        try:
            box = self._path(name, part).read_bytes()
            return AESGCM(key).decrypt(box[:12], box[12:], self._bound(username, name, part))
        except (OSError, InvalidTag, ValueError):
            raise Damaged("this image can't be opened") from None

    def delete(self, name: str) -> None:
        for part in PARTS:
            self._path(name, part).unlink(missing_ok=True)
