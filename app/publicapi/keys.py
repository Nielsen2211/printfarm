"""API keys: long random tokens for programs (a webshop, a spreadsheet, a script) that use /api/v1.

Only the SHA-256 of a key is stored; the key itself is shown once when it is made.
"""
from __future__ import annotations

import hashlib
import secrets
import time

from ..db import Database
from ..i18n import tr

PREFIX = "pf_"
SCOPES = ("read", "write")
TOUCH_EVERY_S = 60  # how often "last used" is written, so busy scripts don't write on every call


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_from_headers(headers: dict[str, str]) -> str | None:
    """The key from ``Authorization: Bearer pf_...`` or ``X-API-Key: pf_...``."""
    auth = headers.get("authorization", "")
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip() or None
    return headers.get("x-api-key", "").strip() or None


class ApiKeys:
    def __init__(self, db: Database):
        self.db = db
        self._touched: dict[int, float] = {}

    def create(self, name: str, scope: str = "read") -> dict:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError(tr("Give the key a name, e.g. Webshop"))
        if scope not in SCOPES:
            raise ValueError(tr("Unknown access level"))
        token = PREFIX + secrets.token_urlsafe(32)
        kid = self.db.execute("INSERT INTO api_keys (name, prefix, key_hash, scope, created_at) VALUES (?,?,?,?,?)",
                              (name, token[:10], _hash(token), scope, time.time()))
        return self.get(kid) | {"key": token}

    def get(self, kid: int) -> dict | None:
        r = self.db.one("SELECT id, name, prefix, scope, created_at, last_used_at, last_ip FROM api_keys WHERE id = ?", (kid,))
        return dict(r) if r else None

    def list(self) -> list[dict]:
        return self.db.query("SELECT id, name, prefix, scope, created_at, last_used_at, last_ip FROM api_keys ORDER BY id")

    def update(self, kid: int, name: str | None = None, scope: str | None = None) -> dict:
        if not self.get(kid):
            raise LookupError(tr("API key not found"))
        if scope is not None:
            if scope not in SCOPES:
                raise ValueError(tr("Unknown access level"))
            self.db.execute("UPDATE api_keys SET scope = ? WHERE id = ?", (scope, kid))
        if name is not None and name.strip():
            self.db.execute("UPDATE api_keys SET name = ? WHERE id = ?", (name.strip()[:60], kid))
        return self.get(kid)

    def delete(self, kid: int) -> bool:
        self._touched.pop(kid, None)
        found = self.get(kid) is not None
        self.db.execute("DELETE FROM api_keys WHERE id = ?", (kid,))
        return found

    def check(self, token: str | None, ip: str = "") -> dict | None:
        """The key's row for a valid token, else None."""
        if not token or not token.startswith(PREFIX) or len(token) > 200:
            return None
        r = self.db.one("SELECT id, name, scope FROM api_keys WHERE key_hash = ?", (_hash(token),))
        if not r:
            return None
        now = time.time()
        if now - self._touched.get(r["id"], 0) > TOUCH_EVERY_S:
            self._touched[r["id"]] = now
            self.db.execute("UPDATE api_keys SET last_used_at = ?, last_ip = ? WHERE id = ?", (now, ip[:60], r["id"]))
        return dict(r)
