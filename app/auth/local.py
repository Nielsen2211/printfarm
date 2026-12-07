"""Local admin key: lets the SSH setup menu (spoolmill-setup, running as root on this computer) use the app's API.

At start the app writes a random key to ``<data>/.local-admin`` (only the Spoolmill user and root can read it; the
name starts with a dot, so backups skip it). A request that carries it in ``X-Spoolmill-Local`` and comes straight
from this computer (loopback, not through a proxy such as ``tailscale serve``) counts as the owner. Whoever can read
that file can already change Spoolmill's database, so this gives nothing new away.
"""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

FILE = ".local-admin"
HEADER = "x-spoolmill-local"
LEGACY_HEADER = "x-printfarm-local"  # legacy-name: a setup menu installed before the rename sends this
LOOPBACK = {"127.0.0.1", "::1"}


class LocalAdmin:
    def __init__(self, data_dir: str | Path | None):
        self.token = ""
        if data_dir is None:
            return
        path = Path(data_dir) / FILE
        token = secrets.token_urlsafe(32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(FILE + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(token)
            os.replace(tmp, path)
            self.token = token
        except OSError:
            self.token = ""

    def check(self, scope, headers: dict[str, str]) -> bool:
        sent = headers.get(HEADER, "") or headers.get(LEGACY_HEADER, "")
        if not self.token or not sent or headers.get("x-forwarded-for") or headers.get("x-forwarded-host"):
            return False
        ip = (scope.get("client") or ("", 0))[0] or ""
        return ip in LOOPBACK and hmac.compare_digest(sent.encode(), self.token.encode())
