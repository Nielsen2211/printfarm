"""Login for Spoolmill: the owner's username and password, more people with a role, cookie sessions,
brute-force protection.

Login is off until a password is set (in the setup wizard or under Access). Once set,
every /api/... call and the live WebSocket need a valid session cookie. The owner can then add more people
(``auth_users``), each with a role from ``roles.py``. Without extra people nothing changes for the owner.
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
from .roles import ROLES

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


_DUMMY = hash_password("not a password")


def check_new_password(new: str) -> None:
    if len(new or "") < MIN_LENGTH:
        raise ValueError(tr("The password must be at least {n} characters.", n=MIN_LENGTH))
    if new.strip() != new:
        raise ValueError(tr("The password can't start or end with a space."))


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
        return self.authenticate(username, password) is not None

    def authenticate(self, username: str, password: str) -> dict | None:
        """Who logs in: {"user_id": None (the owner) or an auth_users id, "role"}, or None.

        Username is compared without case and extra spaces; installs without a username only check the password."""
        stored = self.username
        name = " ".join((username or "").split())
        if not stored or name.casefold() == stored.casefold():
            return {"user_id": None, "role": "owner", "username": stored} if self.verify(password) else None
        row = self.db.one("SELECT id, username, password, role FROM auth_users WHERE username = ? COLLATE NOCASE", (name,))
        if row and check_password(password or "", row["password"]):
            self.db.execute("UPDATE auth_users SET last_login = ? WHERE id = ?", (time.time(), row["id"]))
            return {"user_id": row["id"], "role": row["role"], "username": row["username"]}
        check_password(password or "", row["password"] if row else _DUMMY)  # same time either way
        return None

    def set_username(self, name: str, current: str) -> None:
        if not self.verify(current or ""):
            raise PermissionError(tr("The password is wrong."))
        name = self.clean_username(name)
        if self.db.one("SELECT id FROM auth_users WHERE username = ? COLLATE NOCASE", (name,)):
            raise ValueError(tr("Someone else already has that username."))
        self.prefs.update({"username": name})

    def set_password(self, new: str, current: str | None = None, force: bool = False, username: str | None = None) -> None:
        if self.enabled and not force and not self.verify(current or ""):
            raise PermissionError(tr("The current password is wrong."))
        user = self.clean_username(username) if username is not None else None
        if user and self.db.one("SELECT id FROM auth_users WHERE username = ? COLLATE NOCASE", (user,)):
            raise ValueError(tr("Someone else already has that username."))
        check_new_password(new)
        self.prefs.update({"password": hash_password(new)} | ({"username": user} if user is not None else {}))

    def remove_password(self, current: str) -> None:
        if not self.verify(current):
            raise PermissionError(tr("The password is wrong."))
        if self.users():
            raise ValueError(tr("Remove the other people first. Without a login they could not be told apart."))
        self.reset()

    def reset(self) -> None:
        """Turn login off and log every device out (also used by `python run.py --reset-password`)."""
        self.prefs.update({"password": "", "username": ""})
        self.db.execute("DELETE FROM auth_sessions")

    # ---- sessions -------------------------------------------------
    def create_session(self, remember: bool, user_agent: str = "", ip: str = "",
                       user_id: int | None = None) -> tuple[str, int]:
        """Returns (token, max_age_s). Only the token's hash is stored. ``user_id`` None = the owner."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        ttl = REMEMBER_DAYS * 86400 if remember else SHORT_HOURS * 3600
        self.db.execute("INSERT INTO auth_sessions (token_hash, device, ip, remember, created_at, last_seen, expires_at, user_id) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (_token_hash(token), describe_device(user_agent), ip, int(remember), now, now, now + ttl, user_id))
        self.db.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
        return token, ttl

    def session(self, token: str | None) -> dict | None:
        if not token:
            return None
        row = self.db.one("SELECT s.*, u.username AS user_name, u.role AS user_role FROM auth_sessions s "
                          "LEFT JOIN auth_users u ON u.id = s.user_id WHERE s.token_hash = ?", (_token_hash(token),))
        now = time.time()
        if not row or row["expires_at"] < now or (row["user_id"] is not None and row["user_role"] is None):
            return None
        row["role"] = row["user_role"] or "owner"
        row["username"] = row["user_name"] if row["user_id"] is not None else self.username
        if now - row["last_seen"] > 60:  # keep "last seen" fresh without a write on every request
            # remembered sessions slide: using the app keeps you logged in
            exp = now + REMEMBER_DAYS * 86400 if row["remember"] else row["expires_at"]
            self.db.execute("UPDATE auth_sessions SET last_seen = ?, expires_at = ? WHERE id = ?", (now, exp, row["id"]))
            row["last_seen"], row["expires_at"] = now, exp
        return row

    def sessions(self, user_id: int | None = None, everyone: bool = True) -> list[dict]:
        """Logged-in devices: everyone's (for an owner, with whose they are) or only those of ``user_id``."""
        rows = self.db.query("SELECT s.id, s.device, s.ip, s.remember, s.created_at, s.last_seen, s.expires_at, s.user_id, "
                             "u.username AS user_name FROM auth_sessions s LEFT JOIN auth_users u ON u.id = s.user_id "
                             "WHERE s.expires_at >= ? ORDER BY s.last_seen DESC", (time.time(),))
        if not everyone:
            rows = [r for r in rows if r["user_id"] == user_id]
        for r in rows:
            r["who"] = r.pop("user_name") if r["user_id"] is not None else self.username
        return rows

    def logout(self, token: str | None) -> None:
        if token:
            self.db.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))

    def revoke(self, sid: int, user_id: int | None = None, everyone: bool = True) -> None:
        if everyone:
            self.db.execute("DELETE FROM auth_sessions WHERE id = ?", (sid,))
        else:
            self.db.execute("DELETE FROM auth_sessions WHERE id = ? AND user_id IS ?", (sid, user_id))

    def revoke_others(self, keep_id: int | None, user_id: int | None = None, everyone: bool = True) -> int:
        """Log out other devices: every device (owner), or only this person's other devices."""
        where, args = "id != ?", [keep_id or 0]
        if not everyone:
            where += " AND user_id IS ?"
            args.append(user_id)
        n = self.db.one(f"SELECT COUNT(*) AS n FROM auth_sessions WHERE {where}", args)["n"]
        self.db.execute(f"DELETE FROM auth_sessions WHERE {where}", args)
        return n

    # ---- more people ------------------------------------------------
    def users(self) -> list[dict]:
        return self.db.query("SELECT id, username, role, created_at, last_login FROM auth_users ORDER BY created_at, id")

    def user(self, uid: int) -> dict | None:
        return self.db.one("SELECT id, username, role, created_at, last_login FROM auth_users WHERE id = ?", (uid,))

    @staticmethod
    def _role(role: str) -> str:
        if role not in ROLES:
            raise ValueError(tr("Unknown role"))
        return role

    def _free_name(self, name: str, uid: int | None = None) -> str:
        name = self.clean_username(name)
        if self.username and name.casefold() == self.username.casefold():
            raise ValueError(tr("Someone else already has that username."))
        row = self.db.one("SELECT id FROM auth_users WHERE username = ? COLLATE NOCASE", (name,))
        if row and row["id"] != uid:
            raise ValueError(tr("Someone else already has that username."))
        return name

    def add_user(self, username: str, password: str, role: str) -> dict:
        if not self.enabled:
            raise ValueError(tr("Turn on login first."))
        if not self.username:
            raise ValueError(tr("Give yourself a username first, so Spoolmill can tell you apart."))
        name = self._free_name(username)
        check_new_password(password)
        uid = self.db.execute("INSERT INTO auth_users (username, password, role, created_at) VALUES (?, ?, ?, ?)",
                              (name, hash_password(password), self._role(role), time.time()))
        return self.user(uid)

    def update_user(self, uid: int, username: str | None = None, role: str | None = None,
                    password: str | None = None) -> dict:
        if not self.user(uid):
            raise LookupError(tr("That person no longer exists."))
        changes: dict = {}
        if username is not None:
            changes["username"] = self._free_name(username, uid)
        if role is not None:
            changes["role"] = self._role(role)
        if password:
            check_new_password(password)
            changes["password"] = hash_password(password)
        if changes:
            self.db.execute(f"UPDATE auth_users SET {', '.join(k + ' = ?' for k in changes)} WHERE id = ?",
                            (*changes.values(), uid))
        if "password" in changes:   # their devices log in again with the new password (a new role works at once)
            self.db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (uid,))
        return self.user(uid)

    def set_user_password(self, uid: int, new: str, current: str) -> None:
        """A person (not the owner) changes their own password."""
        row = self.db.one("SELECT password FROM auth_users WHERE id = ?", (uid,))
        if not row or not check_password(current or "", row["password"]):
            raise PermissionError(tr("The current password is wrong."))
        check_new_password(new)
        self.db.execute("UPDATE auth_users SET password = ? WHERE id = ?", (hash_password(new), uid))

    def delete_user(self, uid: int) -> None:
        self.db.execute("DELETE FROM auth_sessions WHERE user_id = ?", (uid,))
        self.db.execute("DELETE FROM auth_users WHERE id = ?", (uid,))
