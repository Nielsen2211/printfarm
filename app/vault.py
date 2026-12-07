"""Encryption of stored secrets (printer access codes, passwords, API tokens) in the database.

A random 256-bit key lives in ``<data>/.secret-key`` (readable only by the Spoolmill user). Values are
encrypted with a stream cipher built from HMAC-SHA256 in counter mode and authenticated with a second
HMAC-SHA256 (encrypt-then-MAC), so it needs only the standard library and runs fine on a Raspberry Pi.

What it protects: the database file on its own, e.g. a backup on a USB stick or NAS, a copy sent for
help, or a stolen SD card image without the key file. Backups never include the key (files starting with
"." are skipped), so codes in a backup can only be read by this Spoolmill. Moving to a new computer:
copy ``.secret-key`` along, or type the printer codes again.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
from pathlib import Path

PREFIX = "enc:v1:"
KEY_FILE = ".secret-key"
_NONCE = 16
_TAG = 16
log = logging.getLogger(__name__)


class VaultError(Exception):
    """A value could not be decrypted (wrong key or damaged)."""


class Vault:
    def __init__(self, key: bytes, path: Path | None = None, created: bool = False):
        if len(key) < 32:
            raise ValueError("key too short")
        self.path, self.created = path, created
        self._enc = hmac.new(key, b"printfarm-enc", hashlib.sha256).digest()
        self._mac = hmac.new(key, b"printfarm-mac", hashlib.sha256).digest()
        self.fingerprint = hashlib.sha256(key).hexdigest()[:12]

    @classmethod
    def ephemeral(cls) -> "Vault":
        return cls(secrets.token_bytes(32))

    @classmethod
    def for_data_dir(cls, data_dir: Path | str) -> "Vault":
        """Load the key from the data folder, or make one the first time."""
        path = Path(data_dir) / KEY_FILE
        if path.is_file():
            raw = path.read_text().strip()
            try:
                return cls(bytes.fromhex(raw), path)
            except ValueError:
                log.error("%s is damaged; stored printer codes cannot be read", path)
                raise
        path.parent.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(key.hex() + "\n")
        return cls(key, path, created=True)

    # ------------------------------------------------------------------
    def _stream(self, nonce: bytes, n: int) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < n:
            out += hmac.new(self._enc, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
            counter += 1
        return bytes(out[:n])

    def encrypt(self, text: str) -> str:
        if text is None or text == "" or is_encrypted(text):
            return text
        data = str(text).encode()
        nonce = secrets.token_bytes(_NONCE)
        ct = bytes(a ^ b for a, b in zip(data, self._stream(nonce, len(data))))
        tag = hmac.new(self._mac, nonce + ct, hashlib.sha256).digest()[:_TAG]
        return PREFIX + base64.urlsafe_b64encode(nonce + ct + tag).decode().rstrip("=")

    def decrypt(self, value: str) -> str:
        """Plain text is returned unchanged (stored before encryption existed)."""
        if not is_encrypted(value):
            return value
        body = value[len(PREFIX):]
        try:
            raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        except ValueError as e:
            raise VaultError("damaged value") from e
        if len(raw) < _NONCE + _TAG:
            raise VaultError("damaged value")
        nonce, ct, tag = raw[:_NONCE], raw[_NONCE:-_TAG], raw[-_TAG:]
        want = hmac.new(self._mac, nonce + ct, hashlib.sha256).digest()[:_TAG]
        if not hmac.compare_digest(tag, want):
            raise VaultError("wrong key")
        return bytes(a ^ b for a, b in zip(ct, self._stream(nonce, len(ct)))).decode()


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)
