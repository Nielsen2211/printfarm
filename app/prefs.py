"""Typed access to the key/value ``settings`` table, with defaults per feature."""
from __future__ import annotations

import json

from .db import Database


class Prefs:
    """Settings of one feature, stored as ``<prefix>.<key>`` rows with JSON values."""

    def __init__(self, db: Database, prefix: str, defaults: dict):
        self.db, self.prefix, self.defaults = db, prefix, defaults

    def get(self, key: str):
        r = self.db.one("SELECT value FROM settings WHERE key = ?", (f"{self.prefix}.{key}",))
        return json.loads(r["value"]) if r else self.defaults.get(key)

    def all(self) -> dict:
        rows = self.db.query("SELECT key, value FROM settings WHERE key LIKE ?", (f"{self.prefix}.%",))
        stored = {r["key"][len(self.prefix) + 1:]: json.loads(r["value"]) for r in rows}
        return {**self.defaults, **{k: v for k, v in stored.items() if k in self.defaults}}

    def update(self, values: dict):
        for k, v in values.items():
            if k not in self.defaults:
                continue
            self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (f"{self.prefix}.{k}", json.dumps(v)))
