"""Owner login for PrintFarm: a username and password, cookie sessions, brute-force protection.

Login is off until a password is set (in the setup wizard or under Access). Once set,
every /api/... call and the live WebSocket need a valid session cookie.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time

from ..db import Database
from ..i18n import tr
from ..prefs import Prefs
from . import da  # noqa: F401  (Danish texts)

COOKIE = "pf_session"
MIN_LENGTH = 8
MAX_USERNAME = 40
REMEMBER_DAYS = 90           # "Husk mig" sessions
SHORT_HOURS = 12             # browser sessions without "Husk mig"
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, h = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), dklen=len(h) // 2,
                             n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(got.hex(), h)
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def describe_device(user_agent: str) -> str:
    """A short, friendly device name from a User-Agent ("iPhone · Safari")."""
    ua = user_agent or ""
    device = next((name for pat, name in [
        (r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android.*Mobile", "Android phone"), (r"Android", "Android tablet"),
        (r"Macintosh|Mac OS X", "Mac"), (r"Windows", "Windows PC"), (r"CrOS", "Chromebook"), (r"Linux", "Linux"),
    ] if re.search(pat, ua)), "")
    browser = next((name for pat, name in [
        (r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"Firefox/|FxiOS", "Firefox"), (r"CriOS|Chrome/", "Chrome"),
        (r"Safari/", "Safari"),
    ] if re.search(pat, ua)), "")
    return " · ".join(x for x in (device, browser) if x) or "Unknown device"


class Limiter:
    """Slows down password guessing: after 5 wrong tries from one address, wait 30 s, then double up to 15 min."""

    FREE_TRIES = 5
    WINDOW_S = 15 * 60

    def __init__(self):
        self.fails: dict[str, list[float]] = {}
        self.until: dict[str, float] = {}

    def wait_s(self, key: str, now: float | None = None) -> int:
        now = now or time.time()
        return max(0, int(self.until.get(key, 0) - now + 0.999))

    def failed(self, key: str, now: float | None = None) -> None:
        now = now or time.time()
        tries = [x for x in self.fails.get(key, []) if now - x < self.WINDOW_S] + [now]
        self.fails[key] = tries
        extra = len(tries) - self.FREE_TRIES
        if extra >= 0:
            self.until[key] = now + min(30 * 2 ** extra, 15 * 60)

    def ok(self, key: str) -> None:
        self.fails.pop(key, None)
        self.until.pop(key, None)


class AuthService:
    def __init__(self, db: Database):
        self.db = db
        # username "" = set up before usernames existed: the password alone logs in
        self.prefs = Prefs(db, "auth", {"password": "", "username": ""})
        self.limiter = Limiter()

    # ---- password -------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.prefs.get("password"))

    def verify(self, password: str) -> bool:
        stored = self.prefs.get("password")
        return bool(stored) and check_password(password or "", stored)

    @property
    def username(self) -> str:
        return self.prefs.get("username") or ""

    @staticmethod
    def clean_username(name: str) -> str:
        name = " ".join((name or "").split())
        if not name:
            raise ValueError(tr("Choose a username."))
        if len(name) > MAX_USERNAME:
            raise ValueError(tr("The username can be at most {n} characters.", n=MAX_USERNAME))
        return name

    def check_login(self, username: str, password: str) -> bool:
        """Username is compared without case and extra spaces; installs without a username only check the password."""
        stored = self.username
        if stored and " ".join((username or "").split()).casefold() != stored.casefold():
            check_password(password or "", self.prefs.get("password") or hash_password("x"))  # same time either way
            return False
        return self.verify(password)

    def set_username(self, name: str, current: str) -> None:
        if not self.verify(current or ""):
            raise PermissionError(tr("The password is wrong."))
        self.prefs.update({"username": self.clean_username(name)})

    def set_password(self, new: str, current: str | None = None, force: bool = False, username: str | None = None) -> None:
        if self.enabled and not force and not self.verify(current or ""):
            raise PermissionError(tr("The current password is wrong."))
        user = self.clean_username(username) if username is not None else None
        if len(new or "") < MIN_LENGTH:
            raise ValueError(tr("The password must be at least {n} characters.", n=MIN_LENGTH))
        if new.strip() != new:
            raise ValueError(tr("The password can't start or end with a space."))
        self.prefs.update({"password": hash_password(new)} | ({"username": user} if user is not None else {}))

    def remove_password(self, current: str) -> None:
        if not self.verify(current):
            raise PermissionError(tr("The password is wrong."))
        self.reset()

    def reset(self) -> None:
        """Turn login off and log every device out (also used by `python run.py --reset-password`)."""
        self.prefs.update({"password": "", "username": ""})
        self.db.execute("DELETE FROM auth_sessions")

    # ---- sessions -------------------------------------------------
    def create_session(self, remember: bool, user_agent: str = "", ip: str = "") -> tuple[str, int]:
        """Returns (token, max_age_s). Only the token's hash is stored."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        ttl = REMEMBER_DAYS * 86400 if remember else SHORT_HOURS * 3600
        self.db.execute("INSERT INTO auth_sessions (token_hash, device, ip, remember, created_at, last_seen, expires_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (_token_hash(token), describe_device(user_agent), ip, int(remember), now, now, now + ttl))
        self.db.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
        return token, ttl

    def session(self, token: str | None) -> dict | None:
        if not token:
            return None
        row = self.db.one("SELECT * FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))
        now = time.time()
        if not row or row["expires_at"] < now:
            return None
        if now - row["last_seen"] > 60:  # keep "last seen" fresh without a write on every request
            # remembered sessions slide: using the app keeps you logged in
            exp = now + REMEMBER_DAYS * 86400 if row["remember"] else row["expires_at"]
            self.db.execute("UPDATE auth_sessions SET last_seen = ?, expires_at = ? WHERE id = ?", (now, exp, row["id"]))
            row["last_seen"], row["expires_at"] = now, exp
        return row

    def sessions(self) -> list[dict]:
        rows = self.db.query("SELECT id, device, ip, remember, created_at, last_seen, expires_at FROM auth_sessions "
                             "WHERE expires_at >= ? ORDER BY last_seen DESC", (time.time(),))
        return rows

    def logout(self, token: str | None) -> None:
        if token:
            self.db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))

    def revoke(self, sid: int) -> None:
        self.db.execute("DELETE FROM auth_sessions WHERE id = ?", (sid,))

    def revoke_others(self, keep_id: int | None) -> int:
        n = self.db.one("SELECT COUNT(*) AS n FROM auth_sessions WHERE id != ?", (keep_id or 0,))["n"]
        self.db.execute("DELETE FROM auth_sessions WHERE id != ?", (keep_id or 0,))
        return n
