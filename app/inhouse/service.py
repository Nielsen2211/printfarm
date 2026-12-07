"""In-house production: requests from colleagues, approval, status, spare parts and usage per department.

Colleagues have their own simple accounts (``inhouse_people``) that only open the request page (``/request``);
they never get into the rest of PrintFarm. The print room (the owner) works in the normal app.
Approved requests go to the print queue tagged ``inhouse:<id>``; the queue's events move them along.
"""
from __future__ import annotations

import calendar
import csv
import hashlib
import io
import asyncio
import json
import logging
import re
import secrets
import shutil
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

from ..auth.service import Limiter, check_password, hash_password
from ..db import Database
from ..i18n import tr
from ..prefs import Prefs
from . import da  # noqa: F401  (Danish texts)

log = logging.getLogger(__name__)
PUSH_PREFIX = "push:"  # a colleague's phone (Web Push), stored in inhouse_people.ntfy_topic; see set_own_push

STATUSES = ("new", "question", "visit", "designing", "prototype", "approved", "queued", "printing", "printed", "ready",
            "collected", "rejected", "cancelled")
DESIGN = ("visit", "designing", "prototype")   # only design requests ("can you make something for this problem?")
OPEN = ("new", "question", *DESIGN, "approved", "queued", "printing", "printed", "ready")
BEFORE_PRINT = ("new", "question", *DESIGN, "approved")
CAN_APPROVE = ("new", "question", *DESIGN)
KINDS = ("print", "design", "file")   # file: "print my own model / this link"
PRIORITIES = {"low": -1, "normal": 0, "high": 1, "urgent": 2}
ROLES = ("requester", "approver")
TAG = "inhouse:"
COOKIE = "pf_request"
SESSION_DAYS = 180
INVITE_DAYS = 14
MIN_PASSWORD = 6
MAX_FILES = 8
MAX_FILE_MB = 200
FILE_EXT = {".stl", ".3mf", ".step", ".stp", ".obj", ".gcode", ".bgcode", ".gco", ".g", ".f3d", ".scad",
            ".png", ".jpg", ".jpeg", ".webp", ".heic", ".gif", ".pdf", ".dxf", ".svg", ".zip", ".txt"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
SLICED_EXT = {".gcode", ".bgcode", ".3mf", ".gco", ".g"}

DEFAULTS = {
    "approval": "parts",        # always | parts (spare parts from the list go straight through) | never
    "auto_max_qty": 20,         # most pieces a spare part may be ordered without approval
    "pickup": "",               # where finished parts are picked up, e.g. "The shelf by the print room"
    "signup_code": "",          # with signup "code": colleagues create their own account with this code
    # Who may create an account on the request page: invite (only people the print room adds), approve (anyone
    # asks, the print room approves), code (anyone with the sign-up code, at once). "" = code if a code is set, else approve.
    "signup": "",
    "signup_domains": "",       # with "approve": work e-mails on these domains are approved at once, e.g. "firma.dk"
    "next_number": 1,
    "notify_requesters": True,  # send a phone message to colleagues who turned messages on (request page → Me)
    "ask_cost_code": True,      # show the cost centre / project fields on the request form
    "auto_release": False,      # printed -> ready for pickup by itself (off: the print room checks and releases it)
    "personal_allowed": True,   # "Non-production": colleagues may ask for something just for fun (Christmas decorations ...)
    "personal_max_qty": 5,
    "personal_label": "",       # own name for "Non-production" ("" = the default, in each user's language)
    # The request page for colleagues (/request). Off: the page and its API are closed; the print room works as before.
    "portal": True,
    "portal_name": "",          # name at the top of the request page ("" = the app's name, farm_name)
    "portal_welcome": "",       # one line under the name on the login page ("" = the default, in each user's language)
    "portal_accent": "",        # "#rrggbb" colour for buttons and links ("" = PrintFarm's own)
    "portal_logo": "",          # file name in <data>/inhouse/brand ("" = none)
}

ACCENT_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
DOMAIN_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
SIGNUP_MODES = ("invite", "approve", "code")
MAX_PENDING = 50   # accounts waiting for approval at one time: keeps a flood of sign-ups from filling the list
LOGO_MAX = 3 * 1024 * 1024
LOGO_TYPES = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}


def _normalize_logo(raw: bytes) -> bytes:
    """With Pillow installed: any picture becomes a PNG of at most 600 px (smaller, and no tricks in odd formats)."""
    try:
        from io import BytesIO

        from PIL import Image as PILImage
    except ImportError:
        return raw
    try:
        im = PILImage.open(BytesIO(raw))
        im.load()
    except Exception:  # noqa: BLE001 - not a picture Pillow knows: checked by its first bytes instead
        return raw
    if im.mode not in ("RGB", "RGBA", "L", "LA"):
        im = im.convert("RGBA")
    im.thumbnail((600, 600))
    buf = BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


class InhouseError(Exception):
    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.code = code


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_login(s: str) -> str:
    return re.sub(r"\s+", "", (s or "").strip().lower())[:80]


def month_range(month: str | None = None) -> tuple[float, float, str]:
    """Start and end (unix) of a month "YYYY-MM" (default: this month)."""
    if month:
        try:
            y, m = (int(x) for x in month.split("-"))
            date(y, m, 1)
        except (ValueError, TypeError):
            raise InhouseError(tr("Pick a month like 2026-03"))
    else:
        d = date.today()
        y, m = d.year, d.month
    start = datetime(y, m, 1).timestamp()
    end = datetime(y, m, calendar.monthrange(y, m)[1], 23, 59, 59).timestamp() + 1
    return start, end, f"{y:04d}-{m:02d}"


def safe_name(name: str) -> str:
    name = Path(name or "file").name
    name = re.sub(r"[^\w.\- ]", "_", name).strip() or "file"
    return name[-120:]


class InhouseService:
    def __init__(self, db: Database, manager, data_dir: Path, app_state=None):
        self.db, self.manager, self.state = db, manager, app_state
        self.prefs = Prefs(db, "inhouse", DEFAULTS)
        self.root = Path(data_dir) / "inhouse"
        self.limiter = Limiter()
        self.printing: dict[int, int] = {}       # printer id -> request id, for the printer card line
        self._tasks: set = set()
        manager.events.subscribe(self.on_event)
        manager.add_view_extra("inhouse", self.view_extra)
        self._load_printing()

    # ------------------------------------------------------------------ basics
    @property
    def enabled(self) -> bool:
        from ..settings import is_enabled
        return is_enabled(self.db, "inhouse")

    @property
    def queue(self):
        return getattr(self.state, "queue", None)

    @property
    def library(self):
        return getattr(self.state, "library", None)

    def changed(self, rid: int | None = None):
        self.manager.broadcast({"type": "inhouse.update", "id": rid})

    def update_settings(self, values: dict) -> dict:
        if "approval" in values and values["approval"] not in ("always", "parts", "never"):
            raise InhouseError(tr("Unknown approval rule"))
        if "signup_code" in values:
            values["signup_code"] = (values["signup_code"] or "").strip()
            if values["signup_code"] and len(values["signup_code"]) < 4:
                raise InhouseError(tr("The sign-up code must be at least 4 characters"))
        if "signup" in values and values["signup"] not in SIGNUP_MODES:
            raise InhouseError(tr("Unknown sign-up rule"))
        if "signup_domains" in values:
            values["signup_domains"] = ", ".join(self._domains(values["signup_domains"], strict=True))
        code_after = values["signup_code"] if "signup_code" in values else self.prefs.get("signup_code")
        if (values.get("signup") or self.prefs.get("signup")) == "code" and not code_after:
            raise InhouseError(tr("Choose a sign-up code first"))
        if "portal_accent" in values:
            values["portal_accent"] = (values["portal_accent"] or "").strip().lower()
            if values["portal_accent"] and not ACCENT_RE.match(values["portal_accent"]):
                raise InhouseError(tr("Pick a colour like #1f6feb"))
        for k in ("portal_name", "portal_welcome"):
            if k in values:
                values[k] = " ".join((values[k] or "").split())
        values.pop("portal_logo", None)  # only set_logo() changes it
        self.prefs.update(values)
        self.changed()
        if "portal" in values and self.state is not None and getattr(self.state, "settings", None):
            # Every open browser hides or shows the request page's links at once.
            self.manager.broadcast({"type": "settings", "settings": self.state.settings.all()})
        return self.settings()

    def settings(self) -> dict:
        """The stored values plus the sign-up rule in effect."""
        return {**self.prefs.all(), "signup_mode": self.signup_mode()}

    def signup_mode(self) -> str:
        m = self.prefs.get("signup")
        if m in SIGNUP_MODES:
            return m
        return "code" if self.prefs.get("signup_code") else "approve"

    @staticmethod
    def _domains(text: str, strict: bool = False) -> list[str]:
        out = []
        for d in re.split(r"[\s,;]+", (text or "").lower()):
            d = d.strip().lstrip("@").strip(".")
            if not d:
                continue
            if not DOMAIN_RE.match(d):
                if strict:
                    raise InhouseError(tr("{domain} is not an e-mail domain. Write it like firma.dk", domain=d))
                continue
            if d not in out:
                out.append(d)
        return out

    def domain_ok(self, email: str) -> bool:
        dom = email.rpartition("@")[2]
        return any(dom == d or dom.endswith("." + d) for d in self._domains(self.prefs.get("signup_domains")))

    # ------------------------------------------------------------------ the request page's look
    @property
    def portal_on(self) -> bool:
        """The request page is open: the module is on and the print room hasn't switched the page off."""
        return self.enabled and bool(self.prefs.get("portal"))

    @property
    def brand_dir(self) -> Path:
        return self.root / "brand"

    def logo_path(self) -> Path | None:
        name = self.prefs.get("portal_logo")
        if not name:
            return None
        p = self.brand_dir / name
        return p if p.is_file() else None

    def logo_url(self, public: bool) -> str:
        """Where the browser loads the logo; the version makes a new logo show at once despite caching."""
        p = self.logo_path()
        if not p:
            return ""
        base = "/api/inhouse/portal/logo" if public else "/api/inhouse/logo"
        return f"{base}?v={int(p.stat().st_mtime)}"

    def brand(self, farm_name: str = "", public: bool = True) -> dict:
        st = self.settings()
        return {"name": st["portal_name"] or farm_name, "welcome": st["portal_welcome"],
                "accent": st["portal_accent"], "logo": self.logo_url(public)}

    def set_logo(self, raw: bytes) -> dict:
        """Save the company logo for the request page (PNG or JPG; with Pillow also WebP/GIF, made a PNG of ≤ 600 px)."""
        if len(raw) > LOGO_MAX:
            raise InhouseError(tr("The logo is too big. Use a picture under 3 MB."), 413)
        raw = _normalize_logo(raw)
        ext = next((e for magic, e in LOGO_TYPES.items() if raw.startswith(magic)), None)
        if not ext:
            raise InhouseError(tr("Use a PNG or JPG picture for the logo."))
        self.brand_dir.mkdir(parents=True, exist_ok=True)
        for old in self.brand_dir.glob("logo.*"):
            old.unlink(missing_ok=True)
        (self.brand_dir / f"logo{ext}").write_bytes(raw)
        self.prefs.update({"portal_logo": f"logo{ext}"})
        self.changed()
        return self.settings()

    def delete_logo(self) -> dict:
        for old in self.brand_dir.glob("logo.*") if self.brand_dir.exists() else ():
            old.unlink(missing_ok=True)
        self.prefs.update({"portal_logo": ""})
        self.changed()
        return self.settings()

    # ------------------------------------------------------------------ departments
    def departments(self, archived: bool = False) -> list[dict]:
        start, _, _ = month_range()
        rows = self.db.query(
            "SELECT d.*, (SELECT COUNT(*) FROM inhouse_people p WHERE p.department_id = d.id AND p.active = 1 AND p.approval = 'approved') AS people,"
            " (SELECT COUNT(*) FROM inhouse_requests r WHERE r.department_id = d.id AND r.status IN"
            f" ({','.join('?' * len(OPEN))})) AS open_requests,"
            " (SELECT COALESCE(SUM(grams),0) FROM inhouse_usage u WHERE u.department_id = d.id AND u.at >= ?) AS month_g,"
            " (SELECT COALESCE(SUM(seconds),0) FROM inhouse_usage u WHERE u.department_id = d.id AND u.at >= ?) AS month_s"
            f" FROM inhouse_departments d {'' if archived else 'WHERE d.archived = 0'} ORDER BY d.archived, d.name COLLATE NOCASE",
            (*OPEN, start, start))
        return [self._dept_view(r) for r in rows]

    @staticmethod
    def _dept_view(r: dict) -> dict:
        out = dict(r)
        out["archived"] = bool(r["archived"])
        used = []
        if r["budget_g"]:
            used.append(r.get("month_g", 0) / r["budget_g"])
        if r["budget_h"]:
            used.append(r.get("month_s", 0) / 3600 / r["budget_h"])
        out["budget_used"] = round(max(used), 3) if used else None
        out["over_budget"] = bool(used) and max(used) >= 1
        return out

    def department(self, did: int | None) -> dict | None:
        if not did:
            return None
        return next((d for d in self.departments(archived=True) if d["id"] == did), None)

    def save_department(self, did: int | None, name: str, cost_centre: str = "", budget_g: float = 0,
                        budget_h: float = 0, archived: bool = False) -> dict:
        name = (name or "").strip()
        if not name:
            raise InhouseError(tr("The department needs a name"))
        dup = self.db.one("SELECT id FROM inhouse_departments WHERE name = ? COLLATE NOCASE AND id != ?", (name, did or 0))
        if dup:
            raise InhouseError(tr("There is already a department called {name}", name=name))
        vals = (name, (cost_centre or "").strip(), max(0, budget_g or 0), max(0, budget_h or 0), int(archived))
        if did:
            if not self.db.one("SELECT id FROM inhouse_departments WHERE id = ?", (did,)):
                raise InhouseError(tr("Department not found"), 404)
            self.db.execute("UPDATE inhouse_departments SET name=?, cost_centre=?, budget_g=?, budget_h=?, archived=? WHERE id=?",
                            (*vals, did))
        else:
            did = self.db.execute("INSERT INTO inhouse_departments (name, cost_centre, budget_g, budget_h, archived, created_at)"
                                  " VALUES (?,?,?,?,?,?)", (*vals, time.time()))
        self.changed()
        return self.department(did)

    def delete_department(self, did: int) -> dict:
        """Delete an unused department; one with requests is archived instead, so the history stays."""
        used = self.db.one("SELECT COUNT(*) AS n FROM inhouse_requests WHERE department_id = ?", (did,))["n"]
        if used:
            self.db.execute("UPDATE inhouse_departments SET archived = 1 WHERE id = ?", (did,))
            self.changed()
            return {"archived": True}
        self.db.execute("DELETE FROM inhouse_departments WHERE id = ?", (did,))
        self.changed()
        return {"deleted": True}

    # ------------------------------------------------------------------ people
    def _person_view(self, r: dict) -> dict:
        return {"id": r["id"], "name": r["name"], "login": r["login"], "email": r["email"], "department_id": r["department_id"],
                "approval": r["approval"], "signup_note": r["signup_note"], "decided_at": r["decided_at"],
                "department": r.get("department") or "", "role": r["role"], "active": bool(r["active"]),
                "has_password": bool(r["password_hash"]), "phone_messages": (r["ntfy_topic"] or "").startswith(PUSH_PREFIX),
                "invite_open": bool(r["invite_hash"]) and (r["invite_expires"] or 0) > time.time(),
                "created_at": r["created_at"], "last_seen": r["last_seen"],
                "requests": r.get("requests", 0)}

    def people(self) -> list[dict]:
        rows = self.db.query(
            "SELECT p.*, d.name AS department, (SELECT COUNT(*) FROM inhouse_requests r WHERE r.person_id = p.id) AS requests"
            " FROM inhouse_people p LEFT JOIN inhouse_departments d ON d.id = p.department_id"
            " ORDER BY p.approval = 'pending' DESC, p.active DESC, p.name COLLATE NOCASE")
        return [self._person_view(r) for r in rows]

    def person(self, pid: int) -> dict | None:
        r = self.db.one("SELECT p.*, d.name AS department FROM inhouse_people p"
                        " LEFT JOIN inhouse_departments d ON d.id = p.department_id WHERE p.id = ?", (pid,))
        return self._person_view(r) if r else None

    @staticmethod
    def _check_email(email: str) -> str:
        email = clean_login(email)
        if email and not EMAIL_RE.match(email):
            raise InhouseError(tr("Write an e-mail address like ole@firma.dk"))
        return email

    def _check_person(self, name: str, login: str, department_id, role: str, pid: int | None = None) -> tuple[str, str]:
        name, login = (name or "").strip(), clean_login(login)
        if not name:
            raise InhouseError(tr("Write the person's name"))
        if len(login) < 2:
            raise InhouseError(tr("The login needs at least 2 characters, e.g. initials or an e-mail"))
        if role not in ROLES:
            raise InhouseError(tr("Unknown role"))
        if department_id and not self.db.one("SELECT id FROM inhouse_departments WHERE id = ?", (department_id,)):
            raise InhouseError(tr("Department not found"), 404)
        if self.db.one("SELECT id FROM inhouse_people WHERE login = ? AND id != ?", (login, pid or 0)):
            raise InhouseError(tr("The login {login} is already used", login=login))
        return name, login

    def add_person(self, name: str, login: str, department_id: int | None = None, role: str = "requester",
                   password: str = "", ntfy_topic: str = "", email: str = "", approval: str = "approved",
                   signup_note: str = "") -> dict:
        name, login = self._check_person(name, login, department_id, role)
        email = self._check_email(email) or (login if EMAIL_RE.match(login) else "")
        pw = self._password_hash(password) if password else ""
        pid = self.db.execute("INSERT INTO inhouse_people (name, login, email, department_id, role, password_hash, ntfy_topic,"
                              " approval, signup_note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (name, login, email, department_id or None, role, pw, (ntfy_topic or "").strip(),
                               approval, (signup_note or "").strip()[:500], time.time()))
        out = self.person(pid)
        if not pw:
            out["invite"] = self.new_invite(pid)
        self.changed()
        return out

    def update_person(self, pid: int, name: str, login: str, department_id: int | None, role: str,
                      active: bool = True, ntfy_topic: str | None = None, password: str = "", email: str | None = None) -> dict:
        old = self.person(pid)
        if not old:
            raise InhouseError(tr("Person not found"), 404)
        name, login = self._check_person(name, login, department_id, role, pid)
        email = old["email"] if email is None else self._check_email(email)
        self.db.execute("UPDATE inhouse_people SET name=?, login=?, email=?, department_id=?, role=?, active=?,"
                        " ntfy_topic=COALESCE(?, ntfy_topic) WHERE id=?",
                        (name, login, email, department_id or None, role, int(active),
                         None if ntfy_topic is None else ntfy_topic.strip(), pid))
        if password:
            self.db.execute("UPDATE inhouse_people SET password_hash = ? WHERE id = ?", (self._password_hash(password), pid))
        if not active or password:
            self.db.execute("DELETE FROM inhouse_sessions WHERE person_id = ?", (pid,))
        self.changed()
        return self.person(pid)

    def delete_person(self, pid: int) -> None:
        # Their requests stay (with the name in `requester`); they just can't log in any more.
        self.db.execute("DELETE FROM inhouse_people WHERE id = ?", (pid,))
        self.changed()

    def new_invite(self, pid: int) -> str:
        """A one-time link token for setting a password (also used for "Forgot password")."""
        token = secrets.token_urlsafe(18)
        self.db.execute("UPDATE inhouse_people SET invite_hash = ?, invite_expires = ? WHERE id = ?",
                        (_hash(token), time.time() + INVITE_DAYS * 86400, pid))
        return token

    @staticmethod
    def _password_hash(password: str) -> str:
        if len(password or "") < MIN_PASSWORD:
            raise InhouseError(tr("The password must be at least {n} characters.", n=MIN_PASSWORD))
        return hash_password(password)

    def invite_info(self, token: str) -> dict:
        r = self.db.one("SELECT * FROM inhouse_people WHERE invite_hash = ? AND active = 1 AND approval = 'approved'",
                        (_hash(token or ""),))
        if not r or (r["invite_expires"] or 0) < time.time():
            raise InhouseError(tr("This link has expired or was already used. Ask the print room for a new one."), 404)
        return {"name": r["name"], "login": r["login"]}

    def accept_invite(self, token: str, password: str) -> str:
        r = self.db.one("SELECT * FROM inhouse_people WHERE invite_hash = ? AND active = 1 AND approval = 'approved'",
                        (_hash(token or ""),))
        if not r or (r["invite_expires"] or 0) < time.time():
            raise InhouseError(tr("This link has expired or was already used. Ask the print room for a new one."), 404)
        self.db.execute("UPDATE inhouse_people SET password_hash = ?, invite_hash = '', invite_expires = NULL WHERE id = ?",
                        (self._password_hash(password), r["id"]))
        self.db.execute("DELETE FROM inhouse_sessions WHERE person_id = ?", (r["id"],))
        return self.create_session(r["id"])

    def signup(self, code: str, name: str, email: str, password: str, department_id: int | None, note: str = "") -> dict:
        """A colleague creates their own account. Returns {"token"} when they may start at once, or {"pending": True}
        when the print room has to approve the account first (they get no session until then)."""
        mode = self.signup_mode()
        if mode == "invite":
            raise InhouseError(tr("You can't sign up here. Ask the print room for a link."), 403)
        if mode == "code":
            want = self.prefs.get("signup_code") or ""
            if not want or not secrets.compare_digest((code or "").strip().lower().encode(), want.lower().encode()):
                raise InhouseError(tr("That code is not right. Ask the print room for the sign-up code."), 403)
        email = clean_login(email)
        if not EMAIL_RE.match(email):
            raise InhouseError(tr("Write your work e-mail, like ole@firma.dk"))
        old = self.db.one("SELECT approval FROM inhouse_people WHERE login = ? OR (email != '' AND email = ?)", (email, email))
        if old and old["approval"] == "pending":
            raise InhouseError(tr("This e-mail is already waiting for the print room to approve it."), 409)
        if old and old["approval"] == "rejected":
            raise InhouseError(tr("The print room did not approve an account for this e-mail. Ask them if you think it's a mistake."), 409)
        if old:
            raise InhouseError(tr("There is already an account with this e-mail. Log in, or ask the print room for a new password link."), 409)
        at_once = mode == "code" or self.domain_ok(email)
        if department_id and not self.db.one("SELECT id FROM inhouse_departments WHERE id = ? AND archived = 0", (department_id,)):
            department_id = None
        if not at_once:
            n = self.db.one("SELECT COUNT(*) AS n FROM inhouse_people WHERE approval = 'pending'")["n"]
            if n >= MAX_PENDING:
                raise InhouseError(tr("Many accounts are waiting for approval right now. Try again later."), 429)
        if not password:
            raise InhouseError(tr("The password must be at least {n} characters.", n=MIN_PASSWORD))
        p = self.add_person(name, email, department_id, "requester", password, email=email,
                            approval="approved" if at_once else "pending", signup_note=note)
        if at_once:
            return {"token": self.create_session(p["id"])}
        self._notify_signup(p["id"])
        return {"pending": True, "name": p["name"], "email": email}

    # ------------------------------------------------------------------ accounts waiting for approval
    def pending_count(self) -> int:
        return self.db.one("SELECT COUNT(*) AS n FROM inhouse_people WHERE approval = 'pending'")["n"]

    def approve_person(self, pid: int, department_id: int | None = None, role: str | None = None,
                       base_url: str = "") -> dict:
        p = self.person(pid)
        if not p:
            raise InhouseError(tr("Person not found"), 404)
        dept = p["department_id"] if department_id is None else (department_id or None)
        if dept and not self.db.one("SELECT id FROM inhouse_departments WHERE id = ?", (dept,)):
            raise InhouseError(tr("Department not found"), 404)
        role = role or p["role"]
        if role not in ROLES:
            raise InhouseError(tr("Unknown role"))
        self.db.execute("UPDATE inhouse_people SET approval = 'approved', active = 1, department_id = ?, role = ?, decided_at = ?"
                        " WHERE id = ?", (dept, role, time.time(), pid))
        if p["approval"] != "approved":
            url = self._portal_url(base_url)
            self._mail(p, tr("Your account is ready"),
                       tr("Hi {name},\n\nThe print room approved your account. You can now log in and order 3D printed parts"
                          " with {login}.", name=p["name"].split(" ")[0], login=p["login"]) + (f"\n\n{url}" if url else ""))
        self.changed()
        return self.person(pid)

    def reject_person(self, pid: int, text: str = "") -> dict:
        p = self.person(pid)
        if not p:
            raise InhouseError(tr("Person not found"), 404)
        self.db.execute("UPDATE inhouse_people SET approval = 'rejected', decided_at = ? WHERE id = ?", (time.time(), pid))
        self.db.execute("DELETE FROM inhouse_sessions WHERE person_id = ?", (pid,))
        if p["approval"] == "pending":
            why = (text or "").strip()
            self._mail(p, tr("About your account on the request page"),
                       tr("Hi {name},\n\nThe print room did not approve your account.", name=p["name"].split(" ")[0])
                       + (f"\n\n{why}" if why else "") + "\n\n" + tr("Ask the print room if you think it's a mistake."))
        self.changed()
        return self.person(pid)

    def _portal_url(self, base_url: str = "") -> str:
        r = self.db.one("SELECT value FROM settings WHERE key = 'notify.app_url'")
        base = (json.loads(r["value"]) if r else "") or base_url
        return base.rstrip("/") + "/request" if base else ""

    # ------------------------------------------------------------------ sessions
    def login(self, login: str, password: str) -> str:
        r = self.db.one("SELECT * FROM inhouse_people WHERE login = ? AND active = 1", (clean_login(login),))
        if not r or not r["password_hash"] or not check_password(password or "", r["password_hash"]):
            raise InhouseError(tr("Wrong login or password."), 401)
        if r["approval"] == "pending":
            raise InhouseError(tr("Your account is waiting for the print room to approve it. Try again later."), 403)
        if r["approval"] == "rejected":
            raise InhouseError(tr("The print room did not approve your account. Ask them if you think it's a mistake."), 403)
        return self.create_session(r["id"])

    def create_session(self, pid: int) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        self.db.execute("INSERT INTO inhouse_sessions (token_hash, person_id, created_at, last_seen, expires_at) VALUES (?,?,?,?,?)",
                        (_hash(token), pid, now, now, now + SESSION_DAYS * 86400))
        self.db.execute("DELETE FROM inhouse_sessions WHERE expires_at < ?", (now,))
        self.db.execute("UPDATE inhouse_people SET last_seen = ? WHERE id = ?", (now, pid))
        return token

    def session_person(self, token: str | None) -> dict | None:
        if not token:
            return None
        s = self.db.one("SELECT * FROM inhouse_sessions WHERE token_hash = ?", (_hash(token),))
        now = time.time()
        if not s or s["expires_at"] < now:
            return None
        p = self.db.one("SELECT p.*, d.name AS department FROM inhouse_people p"
                        " LEFT JOIN inhouse_departments d ON d.id = p.department_id"
                        " WHERE p.id = ? AND p.active = 1 AND p.approval = 'approved'", (s["person_id"],))
        if not p:
            return None
        if now - s["last_seen"] > 300:
            self.db.execute("UPDATE inhouse_sessions SET last_seen = ?, expires_at = ? WHERE id = ?",
                            (now, now + SESSION_DAYS * 86400, s["id"]))
            self.db.execute("UPDATE inhouse_people SET last_seen = ? WHERE id = ?", (now, p["id"]))
        return p

    def logout(self, token: str | None) -> None:
        if token:
            self.db.execute("DELETE FROM inhouse_sessions WHERE token_hash = ?", (_hash(token),))

    def set_own_password(self, person: dict, current: str, new: str) -> None:
        if not check_password(current or "", person["password_hash"]):
            raise InhouseError(tr("The current password is wrong."), 403)
        self.db.execute("UPDATE inhouse_people SET password_hash = ? WHERE id = ?", (self._password_hash(new), person["id"]))

    def set_own_push(self, person: dict, sub: dict | None) -> None:
        """Messages on the colleague's own phone (Web Push), or None to stop them. Kept in the old ntfy_topic
        column as "push:" + JSON, so no migration is needed; an old ntfy topic there is simply never used."""
        value = ""
        if sub:
            from ..notify import webpush
            try:
                value = PUSH_PREFIX + json.dumps(webpush.clean_subscription(sub))
            except ValueError as e:
                raise InhouseError(tr("This browser can't receive messages from PrintFarm.")) from e
        self.db.execute("UPDATE inhouse_people SET ntfy_topic = ? WHERE id = ?", (value, person["id"]))

    @staticmethod
    def push_of(person: dict) -> dict | None:
        v = (person or {}).get("ntfy_topic") or ""
        return json.loads(v[len(PUSH_PREFIX):]) if v.startswith(PUSH_PREFIX) else None

    def set_own_settings(self, person: dict, ntfy_topic: str | None = None, department_id: int | None = None) -> None:
        if ntfy_topic is not None:
            self.db.execute("UPDATE inhouse_people SET ntfy_topic = ? WHERE id = ?", (ntfy_topic.strip()[:120], person["id"]))
        if department_id is not None:
            if department_id and not self.db.one("SELECT id FROM inhouse_departments WHERE id = ? AND archived = 0", (department_id,)):
                raise InhouseError(tr("Department not found"), 404)
            self.db.execute("UPDATE inhouse_people SET department_id = ? WHERE id = ?", (department_id or None, person["id"]))

    # ------------------------------------------------------------------ spare parts
    def _part_view(self, r: dict) -> dict:
        f = self.library.get(r["file_id"]) if (self.library and r["file_id"]) else None
        return {**r, "archived": bool(r["archived"]), "department": r.get("department") or "",
                "file": self._file_brief(f), "est_time_s": (f or {}).get("est_time_s"), "filament_g": (f or {}).get("filament_g")}

    @staticmethod
    def _file_brief(f: dict | None) -> dict | None:
        if not f:
            return None
        return {"id": f["id"], "name": f["name"], "filename": f["filename"], "has_thumb": bool(f.get("has_thumb") or f.get("thumbnail_url")),
                "est_time_s": f.get("est_time_s"), "filament_g": f.get("filament_g")}

    def parts(self, q: str = "", archived: bool = False) -> list[dict]:
        rows = self.db.query("SELECT p.*, d.name AS department FROM inhouse_parts p"
                             " LEFT JOIN inhouse_departments d ON d.id = p.department_id"
                             f" {'' if archived else 'WHERE p.archived = 0'} ORDER BY p.times_ordered DESC, p.name COLLATE NOCASE")
        words = [w for w in re.split(r"\s+", (q or "").lower()) if w]
        if words:
            rows = [r for r in rows if all(w in f"{r['name']} {r['description']} {r['location']} {r.get('department') or ''}".lower()
                                           for w in words)]
        return [self._part_view(r) for r in rows]

    def part(self, pid: int) -> dict:
        r = self.db.one("SELECT p.*, d.name AS department FROM inhouse_parts p"
                        " LEFT JOIN inhouse_departments d ON d.id = p.department_id WHERE p.id = ?", (pid,))
        if not r:
            raise InhouseError(tr("Spare part not found"), 404)
        return self._part_view(r)

    def save_part(self, pid: int | None, name: str, description: str = "", location: str = "", file_id: int | None = None,
                  plate: int = 1, material: str = "", default_qty: int = 1, department_id: int | None = None,
                  archived: bool = False) -> dict:
        name = (name or "").strip()
        if not name:
            raise InhouseError(tr("The spare part needs a name"))
        if file_id and self.library and not self.library.get(file_id):
            raise InhouseError(tr("The file isn't in the library"), 404)
        vals = (name, (description or "").strip(), (location or "").strip(), file_id or None, max(1, plate or 1),
                (material or "").strip(), max(1, default_qty or 1), department_id or None, int(archived))
        if pid:
            self.part(pid)
            self.db.execute("UPDATE inhouse_parts SET name=?, description=?, location=?, file_id=?, plate=?, material=?,"
                            " default_qty=?, department_id=?, archived=? WHERE id=?", (*vals, pid))
        else:
            pid = self.db.execute("INSERT INTO inhouse_parts (name, description, location, file_id, plate, material, default_qty,"
                                  " department_id, archived, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)", (*vals, time.time()))
        self.changed()
        return self.part(pid)

    def delete_part(self, pid: int) -> None:
        self.part(pid)
        self.db.execute("DELETE FROM inhouse_parts WHERE id = ?", (pid,))
        self.changed()

    def part_from_request(self, rid: int) -> dict:
        r = self._row(rid)
        if r["part_id"]:
            return self.part(r["part_id"])
        p = self.save_part(None, r["title"], r["description"], "", r["file_id"], r["plate"], r["material"],
                           r["qty"], r["department_id"])
        self.db.execute("UPDATE inhouse_requests SET part_id = ? WHERE id = ?", (p["id"], rid))
        self._log(rid, "Print room", "note", None, tr("Saved as spare part \"{name}\"", name=p["name"]))
        return p

    # ------------------------------------------------------------------ requests
    def _row(self, rid: int) -> dict:
        r = self.db.one("SELECT * FROM inhouse_requests WHERE id = ?", (rid,))
        if not r:
            raise InhouseError(tr("Request not found"), 404)
        return r

    def _log(self, rid: int, who: str, kind: str, status: str | None = None, text: str = ""):
        self.db.execute("INSERT INTO inhouse_events (request_id, at, who, kind, status, text) VALUES (?,?,?,?,?,?)",
                        (rid, time.time(), who or "", kind, status, (text or "").strip()[:4000]))

    def _set_status(self, rid: int, status: str, who: str, text: str = "", **fields):
        now = time.time()
        cols = {"status": status, "updated_at": now, **fields}
        if status in ("approved", "queued", "rejected") and "decided_at" not in cols:
            row = self._row(rid)
            if row["status"] in CAN_APPROVE:
                cols["decided_at"], cols["decided_by"] = now, who
        if status == "ready":
            cols.setdefault("ready_at", now)
        if status == "collected":
            cols.setdefault("collected_at", now)
        self.db.execute(f"UPDATE inhouse_requests SET {', '.join(k + ' = ?' for k in cols)} WHERE id = ?", (*cols.values(), rid))
        self._log(rid, who, "status", status, text)
        self.changed(rid)
        self._tell_requester(rid, status, text)

    def _views(self, rows: list[dict], internal: bool) -> list[dict]:
        if not rows:
            return []
        depts = {d["id"]: d for d in self.db.query("SELECT id, name, cost_centre FROM inhouse_departments")}
        parts = {p["id"]: p["name"] for p in self.db.query("SELECT id, name FROM inhouse_parts")}
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        files: dict[int, list] = {}
        for a in self.db.query(f"SELECT * FROM inhouse_attachments WHERE request_id IN ({marks}) ORDER BY id", ids):
            files.setdefault(a["request_id"], []).append(
                {"id": a["id"], "filename": a["filename"], "size": a["size"], "internal": bool(a["internal"]),
                 "image": Path(a["filename"]).suffix.lower() in IMAGE_EXT,
                 "sliced": Path(a["filename"]).suffix.lower() in SLICED_EXT})
        etas = self._etas() if any(r["status"] in ("queued", "printing") for r in rows) else {}
        today = date.today().isoformat()
        out = []
        for r in rows:
            d = depts.get(r["department_id"]) or {}
            lib = self.library.get(r["file_id"]) if (self.library and r["file_id"]) else None
            v = {**r, "ref": f"#{r['number']}", "department": d.get("name", ""), "cost_centre": d.get("cost_centre", ""),
                 "part": {"id": r["part_id"], "name": parts.get(r["part_id"], "")} if r["part_id"] else None,
                 "file": self._file_brief(lib), "attachments": files.get(r["id"], []),
                 "eta": etas.get(r["id"]), "late": bool(r["needed_by"] and r["needed_by"] < today and r["status"] in OPEN
                                                         and r["status"] != "ready")}
            if not internal:
                v["attachments"] = [a for a in v["attachments"] if not a["internal"]]
            out.append(v)
        return out

    def _etas(self) -> dict[int, float | None]:
        """When each request in the queue is expected to be done (from the queue plan)."""
        q = self.queue
        if not q:
            return {}
        try:
            items = q.items(status="active", with_eta=True)
        except Exception:  # noqa: BLE001 - an estimate is a nice-to-have
            return {}
        out: dict[int, float | None] = {}
        for it in items:
            tag = it.get("tag") or ""
            if tag.startswith(TAG):
                rid = int(tag[len(TAG):])
                eta = it.get("eta")
                if eta is None and it.get("runs"):
                    eta = time.time() + max((r.get("remaining_s") or 0) for r in it["runs"])
                if eta is not None:
                    out[rid] = max(out.get(rid) or 0, eta)
        return out

    def requests(self, status: str = "open", person_id: int | None = None, department_id: int | None = None,
                 q: str = "", limit: int = 500, internal: bool = True) -> list[dict]:
        where, params = [], []
        if status == "open":
            where.append(f"status IN ({','.join('?' * len(OPEN))})")
            params += OPEN
        elif status == "closed":
            where.append("status IN ('collected', 'rejected', 'cancelled')")
        elif status in STATUSES:
            where.append("status = ?")
            params.append(status)
        if person_id:
            where.append("person_id = ?")
            params.append(person_id)
        if department_id:
            where.append("department_id = ?")
            params.append(department_id)
        rows = self.db.query(
            f"SELECT * FROM inhouse_requests {'WHERE ' + ' AND '.join(where) if where else ''}"
            " ORDER BY CASE status WHEN 'new' THEN 0 WHEN 'question' THEN 1 WHEN 'visit' THEN 2 WHEN 'designing' THEN 2"
            " WHEN 'prototype' THEN 2 WHEN 'approved' THEN 3 WHEN 'printing' THEN 4 WHEN 'queued' THEN 5 WHEN 'ready' THEN 6"
            " ELSE 7 END,"
            " CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,"
            " COALESCE(needed_by, '9999'), id DESC LIMIT ?", (*params, max(1, min(limit, 5000))))
        words = [w for w in re.split(r"\s+", (q or "").lower().lstrip("#")) if w]
        if words:
            rows = [r for r in rows if all(w in f"{r['number']} {r['title']} {r['description']} {r['requester']} {r['cost_code']} "
                                                 f"{r['project']} {r['location']}".lower() for w in words)]
        return self._views(rows, internal)

    def request(self, rid: int, internal: bool = True) -> dict:
        v = self._views([self._row(rid)], internal)[0]
        ev = self.db.query("SELECT * FROM inhouse_events WHERE request_id = ? ORDER BY at, id", (rid,))
        v["events"] = [e for e in ev if internal or e["kind"] != "note"]
        v["buy"] = self.buy_items(rid)
        if not internal:
            v["attachments"] = [a for a in v["attachments"] if not a["internal"]]
        if internal and self.queue:
            v["queue_items"] = [{"id": i["id"], "copies": i["copies"], "done": i["done"], "printing": i["printing"],
                                 "status": i["status"], "held": i["held"]} for i in self.queue.items(status="all", tag=f"{TAG}{rid}")]
        return v

    def by_token(self, token: str) -> dict:
        r = self.db.one("SELECT id FROM inhouse_requests WHERE token = ?", (token or "",))
        if not r:
            raise InhouseError(tr("Request not found"), 404)
        return self.request(r["id"], internal=False)

    def counts(self) -> dict:
        rows = self.db.query("SELECT status, priority, COUNT(*) AS n FROM inhouse_requests WHERE status IN"
                             f" ({','.join('?' * len(OPEN))}) GROUP BY status, priority", OPEN)
        out = {s: 0 for s in OPEN}
        urgent = 0
        for r in rows:
            out[r["status"]] += r["n"]
            if r["priority"] == "urgent" and r["status"] in ("new", "question", "approved"):
                urgent += r["n"]
        today = date.today().isoformat()
        late = self.db.one("SELECT COUNT(*) AS n FROM inhouse_requests WHERE needed_by < ? AND status IN"
                           f" ({','.join('?' * len(OPEN))}) AND status != 'ready'", (today, *OPEN))["n"]
        out["accounts"] = self.pending_count()
        design = self.db.one("SELECT COUNT(*) AS n FROM inhouse_requests WHERE kind = 'design' AND status IN"
                             f" ({','.join('?' * len(OPEN))})", OPEN)["n"]
        return {**out, "urgent": urgent, "late": late, "to_decide": out["new"] + out["approved"] + out["printed"], "design": design,
                "to_buy": len(self.shopping_list())}

    def create(self, *, title: str, qty: int = 1, description: str = "", needed_by: str | None = None,
               priority: str = "normal", department_id: int | None = None, cost_code: str = "", project: str = "",
               part_id: int | None = None, file_id: int | None = None, plate: int | None = None, material: str = "",
               person: dict | None = None, requester: str = "", by_print_room: bool = False,
               kind: str = "print", location: str = "", personal: bool = False, link: str = "", colour: str = "") -> dict:
        title = (title or "").strip()
        part = self.part(part_id) if part_id else None
        if not title and part:
            title = part["name"]
        if not title:
            raise InhouseError(tr("Write what you need"))
        if not 1 <= int(qty or 0) <= 10000:
            raise InhouseError(tr("Quantity must be between 1 and 10000"))
        if priority not in PRIORITIES:
            raise InhouseError(tr("Unknown priority"))
        if kind not in KINDS:
            raise InhouseError(tr("Unknown kind of request"))
        if kind == "design" and not (description or "").strip():
            raise InhouseError(tr("Describe the problem, so we know what to make"))
        link = (link or "").strip()
        if link and not re.match(r"^https?://[^\s]+$", link):
            raise InhouseError(tr("The link must start with https://"))
        if personal and not by_print_room:
            if not self.prefs.get("personal_allowed"):
                raise InhouseError(tr("Non-production prints are switched off right now"), 403)
            if int(qty) > int(self.prefs.get("personal_max_qty") or 1):
                raise InhouseError(tr("At most {n} pcs for non-production prints", n=self.prefs.get("personal_max_qty")))
            priority = "low"
        if needed_by:
            try:
                date.fromisoformat(needed_by)
            except ValueError:
                raise InhouseError(tr("Pick a date for when you need it"))
        if person and not department_id:
            department_id = person.get("department_id")
        if department_id and not self.db.one("SELECT id FROM inhouse_departments WHERE id = ?", (department_id,)):
            raise InhouseError(tr("Department not found"), 404)
        if file_id and self.library and not self.library.get(file_id):
            raise InhouseError(tr("The file isn't in the library"), 404)
        number = int(self.prefs.get("next_number") or 1)
        last = self.db.one("SELECT MAX(number) AS n FROM inhouse_requests")["n"] or 0
        number = max(number, last + 1)
        self.prefs.update({"next_number": number + 1})
        now = time.time()
        who = (person or {}).get("name") or (requester or "").strip() or "Print room"
        rid = self.db.execute(
            "INSERT INTO inhouse_requests (number, token, person_id, requester, department_id, cost_code, project, title,"
            " description, qty, needed_by, priority, status, part_id, file_id, plate, material, created_at, updated_at,"
            " kind, location, personal, link, colour) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, secrets.token_urlsafe(9), (person or {}).get("id"), who, department_id or None,
             (cost_code or "").strip()[:60], (project or "").strip()[:80], title[:200], (description or "").strip()[:4000],
             int(qty), needed_by or None, priority, "new", part_id or None,
             file_id or (part or {}).get("file_id"), plate or (part or {}).get("plate") or 1,
             (material or (part or {}).get("material") or "").strip()[:60], now, now, kind, (location or "").strip()[:120],
             int(bool(personal)), link[:500], (colour or "").strip()[:60]))
        if part:
            self.db.execute("UPDATE inhouse_parts SET times_ordered = times_ordered + 1 WHERE id = ?", (part_id,))
        self._log(rid, who, "status", "new", "")
        self.changed(rid)
        if by_print_room:
            return self.request(rid)
        # Spare parts from the list (with a print file) may go straight to the queue.
        rule = self.prefs.get("approval")
        dept = self.department(department_id)
        within = int(qty) <= int(self.prefs.get("auto_max_qty") or 0) and not (dept and dept["over_budget"])
        if kind == "print" and not personal and (rule == "never" or (rule == "parts" and part and part.get("file") and within)):
            self.approve(rid, "Automatic", text="Approved automatically" if rule == "parts" else "")
        else:
            self._notify_print_room(rid)
        return self.request(rid, internal=False)

    def can_decide(self, person: dict | None, r: dict) -> bool:
        """The print room always; an approver for their own department (or every department if they have none)."""
        if person is None:
            return True
        if person["role"] != "approver":
            return False
        return not person["department_id"] or person["department_id"] == r["department_id"]

    def approve(self, rid: int, who: str, file_id: int | None = None, plate: int | None = None,
                priority: str | None = None, text: str = "", send: bool = True) -> dict:
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request can't be approved now"), 409)
        if priority:
            if priority not in PRIORITIES:
                raise InhouseError(tr("Unknown priority"))
            self.db.execute("UPDATE inhouse_requests SET priority = ? WHERE id = ?", (priority, rid))
        if file_id:
            if self.library and not self.library.get(file_id):
                raise InhouseError(tr("The file isn't in the library"), 404)
            self.db.execute("UPDATE inhouse_requests SET file_id = ?, plate = ? WHERE id = ?", (file_id, plate or 1, rid))
        r = self._row(rid)
        if send and r["file_id"] and self.queue and self.library and self.library.get(r["file_id"]):
            return self._to_queue(r, who, text)
        if r["status"] != "approved":
            self._set_status(rid, "approved", who, text)
        return self.request(rid)

    def _to_queue(self, r: dict, who: str, text: str = "") -> dict:
        dept = self.department(r["department_id"])
        note = " · ".join(x for x in (f"#{r['number']} {r['title']}", (dept or {}).get("name"), r["requester"]) if x)
        try:
            self.queue.add_item(r["file_id"], copies=r["qty"] - min(r["done_qty"], r["qty"] - 1),
                                priority=PRIORITIES[r["priority"]], tag=f"{TAG}{r['id']}", note=note[:200],
                                plate=r["plate"] or 1, top=r["priority"] == "urgent")
        except ValueError as e:
            raise InhouseError(str(e))
        self._set_status(r["id"], "queued", who, text)
        return self.request(r["id"])

    def send_to_queue(self, rid: int, file_id: int | None = None, plate: int | None = None) -> dict:
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request can't be sent to the queue now"), 409)
        if not (file_id or r["file_id"]):
            raise InhouseError(tr("Choose a print file first"))
        if not self.queue:
            raise InhouseError(tr("Turn on the print queue to print requests from it"), 409)
        return self.approve(rid, "Print room", file_id=file_id, plate=plate)

    def ask(self, rid: int, who: str, text: str) -> dict:
        r = self._row(rid)
        if not (text or "").strip():
            raise InhouseError(tr("Write your question"))
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request is already being made"), 409)
        self._set_status(rid, "question", who, text)
        return self.request(rid)

    def message(self, rid: int, who: str, text: str, from_requester: bool = False, internal: bool = False) -> dict:
        r = self._row(rid)
        if not (text or "").strip():
            raise InhouseError(tr("Write a message"))
        self._log(rid, who, "note" if internal else "message", None, text)
        self.db.execute("UPDATE inhouse_requests SET updated_at = ? WHERE id = ?", (time.time(), rid))
        if from_requester and r["status"] == "question":
            back = self.db.one("SELECT status FROM inhouse_events WHERE request_id = ? AND kind = 'status'"
                               " AND status NOT IN ('question') ORDER BY at DESC, id DESC LIMIT 1", (rid,))
            self._set_status(rid, (back or {}).get("status") if (back or {}).get("status") in BEFORE_PRINT else "new", who, "")
            self._notify_print_room(rid, reply=True)
        elif from_requester:
            self._notify_print_room(rid, reply=True)
        elif not internal:
            self._tell_requester(rid, "message", text)
        self.changed(rid)
        return self.request(rid, internal=not from_requester)

    def reject(self, rid: int, who: str, text: str) -> dict:
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request is already being made. Cancel it instead."), 409)
        if not (text or "").strip():
            raise InhouseError(tr("Tell them why, so they know what to do instead"))
        self._set_status(rid, "rejected", who, text)
        return self.request(rid)

    def cancel(self, rid: int, who: str, text: str = "", by_requester: bool = False) -> dict:
        r = self._row(rid)
        allowed = BEFORE_PRINT if by_requester else OPEN
        if r["status"] not in allowed:
            raise InhouseError(tr("This request is already being made. Ask the print room to stop it."), 409)
        if self.queue:
            self.queue.cancel_by_tag(f"{TAG}{rid}")
        self._set_status(rid, "cancelled", who, text)
        if by_requester:
            self._notify_print_room(rid, cancelled=True)
        return self.request(rid, internal=not by_requester)

    # ---- design requests --------------------------------------------------
    def plan_visit(self, rid: int, who: str, visit_kind: str, at: str | None, text: str = "") -> dict:
        """We come by and measure (visit), or they bring the part/components to us (dropoff)."""
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request is already being made"), 409)
        if visit_kind not in ("visit", "dropoff"):
            raise InhouseError(tr("Choose a visit or a drop-off"))
        if at:
            try:
                datetime.fromisoformat(at)
            except ValueError:
                raise InhouseError(tr("Pick a date and time"))
        self._set_status(rid, "visit", who, text, visit_kind=visit_kind, visit_at=at or None, kind="design")
        return self.request(rid)

    def start_design(self, rid: int, who: str, text: str = "") -> dict:
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT:
            raise InhouseError(tr("This request is already being made"), 409)
        self._set_status(rid, "designing", who, text, kind="design")
        return self.request(rid)

    def prototype(self, rid: int, who: str, file_id: int | None = None, plate: int | None = None, text: str = "") -> dict:
        """Print one test piece. When it is done the request moves to "prototype" so the requester can try it."""
        r = self._row(rid)
        if r["status"] not in ("new", "question", *DESIGN):
            raise InhouseError(tr("This request is already being made"), 409)
        file_id = file_id or r["file_id"]
        if not file_id:
            raise InhouseError(tr("Choose a print file first"))
        if not self.queue or not self.library or not self.library.get(file_id):
            raise InhouseError(tr("The file isn't in the library"), 404)
        self.db.execute("UPDATE inhouse_requests SET file_id = ?, plate = ? WHERE id = ?", (file_id, plate or 1, rid))
        try:
            self.queue.add_item(file_id, copies=1, priority=max(1, PRIORITIES[r["priority"]]), tag=f"{TAG}{rid}",
                                note=f"#{r['number']} {r['title']} · prototype"[:200], plate=plate or 1)
        except ValueError as e:
            raise InhouseError(str(e))
        if r["status"] != "designing":
            self._set_status(rid, "designing", who, text, kind="design")
        self._log(rid, who, "note", None, "Prototype sent to the queue")
        self.changed(rid)
        return self.request(rid)

    def feedback(self, rid: int, who: str, fits: bool, text: str = "") -> dict:
        """The requester tried the prototype: it fits (ready to make), or it needs changes."""
        r = self._row(rid)
        if r["status"] != "prototype":
            raise InhouseError(tr("There is no prototype to try yet"), 409)
        if fits:
            self._log(rid, who, "message", None, ("It fits! " + (text or "")).strip())
        else:
            if not (text or "").strip():
                raise InhouseError(tr("Tell us what should be different"))
            self._set_status(rid, "designing", who, text)
        self._notify_print_room(rid, reply=True)
        self.changed(rid)
        return self.request(rid, internal=False)

    def buy_items(self, rid: int) -> list[dict]:
        return [{**b, "done": bool(b["done"])} for b in
                self.db.query("SELECT * FROM inhouse_buy_items WHERE request_id = ? ORDER BY id", (rid,))]

    def add_buy(self, rid: int, text: str, qty: float = 1, link: str = "") -> dict:
        self._row(rid)
        if not (text or "").strip():
            raise InhouseError(tr("Write what to buy"))
        link = (link or "").strip()
        if link and not link.startswith(("http://", "https://")):
            link = "https://" + link
        self.db.execute("INSERT INTO inhouse_buy_items (request_id, text, qty, link, created_at) VALUES (?,?,?,?,?)",
                        (rid, text.strip()[:200], max(0, qty or 1), link[:500], time.time()))
        self.changed(rid)
        return self.request(rid)

    def update_buy(self, bid: int, done: bool | None = None, text: str | None = None, qty: float | None = None) -> dict:
        b = self.db.one("SELECT * FROM inhouse_buy_items WHERE id = ?", (bid,))
        if not b:
            raise InhouseError(tr("Not found"), 404)
        if done is not None:
            self.db.execute("UPDATE inhouse_buy_items SET done = ? WHERE id = ?", (int(done), bid))
        if text:
            self.db.execute("UPDATE inhouse_buy_items SET text = ? WHERE id = ?", (text.strip()[:200], bid))
        if qty is not None:
            self.db.execute("UPDATE inhouse_buy_items SET qty = ? WHERE id = ?", (max(0, qty), bid))
        self.changed(b["request_id"])
        return self.request(b["request_id"])

    def delete_buy(self, bid: int) -> dict:
        b = self.db.one("SELECT * FROM inhouse_buy_items WHERE id = ?", (bid,))
        if not b:
            raise InhouseError(tr("Not found"), 404)
        self.db.execute("DELETE FROM inhouse_buy_items WHERE id = ?", (bid,))
        self.changed(b["request_id"])
        return self.request(b["request_id"])

    def shopping_list(self) -> list[dict]:
        """Everything still to buy for open design requests."""
        rows = self.db.query("SELECT b.*, r.number, r.title FROM inhouse_buy_items b JOIN inhouse_requests r ON r.id = b.request_id"
                             f" WHERE b.done = 0 AND r.status IN ({','.join('?' * len(OPEN))}) ORDER BY r.number, b.id", OPEN)
        return [{**b, "ref": f"#{b['number']}", "done": False} for b in rows]

    def set_priority(self, rid: int, priority: str, who: str) -> dict:
        if priority not in PRIORITIES:
            raise InhouseError(tr("Unknown priority"))
        r = self._row(rid)
        self.db.execute("UPDATE inhouse_requests SET priority = ?, updated_at = ? WHERE id = ?", (priority, time.time(), rid))
        if self.queue:
            for it in self.queue.items(status="active", tag=f"{TAG}{rid}"):
                self.queue.update_item(it["id"], priority=PRIORITIES[priority])
        if r["priority"] != priority:
            self._log(rid, who, "note", None, tr("Priority: {p}", p=tr(priority.capitalize())))
        self.changed(rid)
        return self.request(rid)

    def update(self, rid: int, **fields) -> dict:
        """Print room edits (title, qty, dates, department, codes, file)."""
        self._row(rid)
        allowed = {"title", "description", "qty", "needed_by", "department_id", "cost_code", "project", "material", "file_id",
                   "plate", "location", "visit_at"}
        vals = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "title" in vals and not str(vals["title"]).strip():
            raise InhouseError(tr("Write what you need"))
        if "qty" in vals and not 1 <= int(vals["qty"]) <= 10000:
            raise InhouseError(tr("Quantity must be between 1 and 10000"))
        for k in ("needed_by", "visit_at"):
            if vals.get(k) == "":
                vals[k] = None
        if vals.get("file_id") == 0:
            vals["file_id"] = None
        if vals.get("department_id") == 0:
            vals["department_id"] = None
        if vals:
            vals["updated_at"] = time.time()
            self.db.execute(f"UPDATE inhouse_requests SET {', '.join(k + ' = ?' for k in vals)} WHERE id = ?", (*vals.values(), rid))
            self.changed(rid)
        return self.request(rid)

    def mark_ready(self, rid: int, who: str, grams: float = 0, minutes: float = 0, text: str = "") -> dict:
        """Printed outside the queue (or by hand): record what it used and tell the requester."""
        r = self._row(rid)
        if r["status"] not in BEFORE_PRINT + ("queued", "printing", "printed"):
            raise InhouseError(tr("This request can't be marked as ready now"), 409)
        if r["status"] == "printed" and not (grams or minutes):
            return self.release(rid, who, text)
        if self.queue:
            self.queue.cancel_by_tag(f"{TAG}{rid}")
        if grams or minutes:
            self._usage(r, grams or 0, (minutes or 0) * 60, r["qty"] - r["done_qty"], "manual")
        self.db.execute("UPDATE inhouse_requests SET done_qty = qty WHERE id = ?", (rid,))
        self._set_status(rid, "ready", who, text)
        return self.request(rid)

    def release(self, rid: int, who: str, text: str = "") -> dict:
        """The print room checked the printed parts: ready for pickup (the requester is told)."""
        r = self._row(rid)
        if r["status"] != "printed":
            raise InhouseError(tr("Only printed parts can be released"), 409)
        self._set_status(rid, "ready", who, text or self.prefs.get("pickup") or "")
        return self.request(rid)

    def misprint(self, rid: int, who: str, qty: int = 0, text: str = "", reprint: bool = True) -> dict:
        """Parts found bad when checked: count them as misprints and print them again."""
        r = self._row(rid)
        if r["status"] not in ("printing", "printed", "ready"):
            raise InhouseError(tr("Only printed parts can be marked as misprints"), 409)
        qty = int(qty or r["done_qty"] or r["qty"])
        if not 1 <= qty <= max(1, r["done_qty"] or r["qty"]):
            raise InhouseError(tr("Between 1 and {n} pieces", n=max(1, r["done_qty"])))
        per_g = (r["grams"] / max(1, r["done_qty"])) if r["done_qty"] else 0
        self.db.execute("INSERT INTO inhouse_usage (request_id, department_id, cost_code, project, at, grams, seconds, parts,"
                        " personal, outcome) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (rid, r["department_id"], r["cost_code"], r["project"], time.time(), per_g * qty, 0, -qty,
                         r["personal"], "misprint"))
        self.db.execute("UPDATE inhouse_requests SET done_qty = MAX(0, done_qty - ?), failed_qty = failed_qty + ? WHERE id = ?",
                        (qty, qty, rid))
        self._log(rid, who, "misprint", None, text or "")
        r = self._row(rid)
        if reprint and r["file_id"] and self.queue and self.library and self.library.get(r["file_id"]):
            busy = self.queue.items(status="active", tag=f"{TAG}{rid}")
            if not busy:
                try:
                    self.queue.add_item(r["file_id"], copies=qty, priority=max(1, PRIORITIES[r["priority"]]), tag=f"{TAG}{rid}",
                                        note=f"#{r['number']} {r['title']} · misprint"[:200], plate=r["plate"] or 1, top=True)
                except ValueError as e:
                    raise InhouseError(str(e))
            if r["status"] != "printing":
                self._set_status(rid, "queued", who, "")
        elif r["status"] != "printing":
            self._set_status(rid, "approved", who, "")
        self.changed(rid)
        return self.request(rid)

    def collected(self, rid: int, who: str) -> dict:
        r = self._row(rid)
        if r["status"] != "ready":
            raise InhouseError(tr("Only parts that are ready can be picked up"), 409)
        self._set_status(rid, "collected", who)
        return self.request(rid)

    def reopen(self, rid: int, who: str) -> dict:
        r = self._row(rid)
        if r["status"] not in ("rejected", "cancelled", "collected", "ready", "printed"):
            raise InhouseError(tr("The request is still open"), 409)
        self._set_status(rid, "new", who, "Opened again")
        return self.request(rid)

    def delete(self, rid: int) -> None:
        r = self._row(rid)
        if r["status"] in ("queued", "printing"):
            raise InhouseError(tr("The request is in the queue. Cancel it first."), 409)
        shutil.rmtree(self.root / "files" / str(rid), ignore_errors=True)
        self.db.execute("DELETE FROM inhouse_requests WHERE id = ?", (rid,))
        self.changed()

    def again(self, rid: int, person: dict | None) -> dict:
        """Order the same thing again (from a request or a scanned label)."""
        r = self._row(rid)
        return self.create(title=r["title"], qty=r["qty"], description=r["description"], priority="normal",
                           department_id=(person or {}).get("department_id") or r["department_id"], cost_code=r["cost_code"],
                           project=r["project"], part_id=r["part_id"], file_id=r["file_id"], plate=r["plate"],
                           material=r["material"], person=person, by_print_room=person is None)

    # ------------------------------------------------------------------ attachments
    def add_attachment(self, rid: int, filename: str, src: Path, internal: bool = False) -> dict:
        name = safe_name(filename)
        ext = Path(name).suffix.lower()
        if ext not in FILE_EXT:
            raise InhouseError(tr("{name}: this type of file can't be attached. Use a 3D file (STL, 3MF, STEP), a photo or a PDF.",
                                  name=name))
        n = self.db.one("SELECT COUNT(*) AS n FROM inhouse_attachments WHERE request_id = ?", (rid,))["n"]
        if n >= MAX_FILES:
            raise InhouseError(tr("At most {n} files per request", n=MAX_FILES))
        size = src.stat().st_size
        if size > MAX_FILE_MB * 1024 * 1024:
            raise InhouseError(tr("{name} is too big (at most {mb} MB)", name=name, mb=MAX_FILE_MB))
        folder = self.root / "files" / str(rid)
        folder.mkdir(parents=True, exist_ok=True)
        stored = f"{n + 1}-{secrets.token_hex(3)}-{name}"
        shutil.move(str(src), folder / stored)
        aid = self.db.execute("INSERT INTO inhouse_attachments (request_id, filename, stored, size, internal, created_at)"
                              " VALUES (?,?,?,?,?,?)", (rid, name, stored, size, int(internal), time.time()))
        self.changed(rid)
        return {"id": aid, "filename": name, "size": size}

    def attachment(self, aid: int) -> tuple[dict, Path]:
        a = self.db.one("SELECT * FROM inhouse_attachments WHERE id = ?", (aid,))
        if not a:
            raise InhouseError(tr("File not found"), 404)
        path = self.root / "files" / str(a["request_id"]) / a["stored"]
        if not path.is_file():
            raise InhouseError(tr("File not found"), 404)
        return a, path

    def delete_attachment(self, aid: int) -> None:
        a, path = self.attachment(aid)
        path.unlink(missing_ok=True)
        self.db.execute("DELETE FROM inhouse_attachments WHERE id = ?", (aid,))
        self.changed(a["request_id"])

    def attachment_to_library(self, aid: int) -> dict:
        """Put an attached, sliced print file in the library (folder "Requests") and use it for the request."""
        if not self.library:
            raise InhouseError(tr("Turn on the print queue to use the library"), 409)
        a, path = self.attachment(aid)
        tmpdir = Path(tempfile.mkdtemp(dir=self.root))
        try:
            tmp = tmpdir / a["filename"]
            shutil.copyfile(path, tmp)
            try:
                f = self.library.add(tmp, a["filename"], folder=tr("Requests"))
            except ValueError as e:
                raise InhouseError(str(e))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        self.db.execute("UPDATE inhouse_requests SET file_id = ?, plate = 1 WHERE id = ?", (f["id"], a["request_id"]))
        self.changed(a["request_id"])
        return f

    # ------------------------------------------------------------------ usage
    def _usage(self, r: dict, grams: float, seconds: float, parts: int, outcome: str):
        self.db.execute("INSERT INTO inhouse_usage (request_id, department_id, cost_code, project, at, grams, seconds, parts,"
                        " personal, outcome) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (r["id"], r["department_id"], r["cost_code"], r["project"], time.time(), max(0, grams),
                         max(0, seconds), max(0, parts), r.get("personal", 0), outcome))
        self.db.execute("UPDATE inhouse_requests SET grams = grams + ?, seconds = seconds + ? WHERE id = ?",
                        (max(0, grams), max(0, seconds), r["id"]))

    def usage(self, month: str | None = None) -> dict:
        start, end, label = month_range(month)
        rows = self.db.query(
            "SELECT u.*, d.name AS department, d.cost_centre FROM inhouse_usage u"
            " LEFT JOIN inhouse_departments d ON d.id = u.department_id WHERE u.at >= ? AND u.at < ?", (start, end))
        depts: dict = {}
        codes: dict = {}
        total = {"grams": 0.0, "seconds": 0.0, "parts": 0, "waste_g": 0.0, "personal_g": 0.0, "personal_parts": 0}
        for u in rows:
            key = u["department_id"] or 0
            d = depts.setdefault(key, {"id": u["department_id"], "name": u["department"] or "", "cost_centre": u["cost_centre"] or "",
                                       "grams": 0.0, "seconds": 0.0, "parts": 0, "waste_g": 0.0, "personal_g": 0.0,
                                       "requests": set()})
            c = codes.setdefault((u["cost_code"], u["project"]), {"cost_code": u["cost_code"], "project": u["project"],
                                                                 "grams": 0.0, "seconds": 0.0, "parts": 0, "requests": set()})
            if u["outcome"] == "misprint":
                # found bad after printing: its filament is already counted; move it to waste and take the parts off
                for agg in (d, c, total):
                    agg["parts"] += u["parts"]
                d["waste_g"] += u["grams"]
                total["waste_g"] += u["grams"]
                if u["personal"]:
                    total["personal_parts"] += u["parts"]
                continue
            aggs = (d, total) if u["personal"] else (d, c, total)  # personal prints never go on a work cost code
            for agg in aggs:
                agg["grams"] += u["grams"]
                agg["seconds"] += u["seconds"]
                agg["parts"] += u["parts"] if u["outcome"] in ("success", "manual") else 0
            if u["personal"]:
                d["personal_g"] += u["grams"]
                total["personal_g"] += u["grams"]
                total["personal_parts"] += u["parts"] if u["outcome"] in ("success", "manual") else 0
            if u["outcome"] in ("failed", "cancelled"):
                d["waste_g"] += u["grams"]
                total["waste_g"] += u["grams"]
            if u["request_id"]:
                d["requests"].add(u["request_id"])
                c["requests"].add(u["request_id"])
        budgets = {d["id"]: d for d in self.db.query("SELECT id, name, cost_centre, budget_g, budget_h FROM inhouse_departments")}
        made = self.db.query("SELECT department_id, COUNT(*) AS n FROM inhouse_requests WHERE created_at >= ? AND created_at < ?"
                             " GROUP BY department_id", (start, end))
        for m in made:
            key = m["department_id"] or 0
            if key not in depts and key in budgets:
                b = budgets[key]
                depts[key] = {"id": key, "name": b["name"], "cost_centre": b["cost_centre"], "grams": 0.0, "seconds": 0.0,
                              "parts": 0, "waste_g": 0.0, "personal_g": 0.0, "requests": set()}
        out_d = []
        for key, d in depts.items():
            b = budgets.get(key) or {}
            req_n = next((m["n"] for m in made if (m["department_id"] or 0) == key), 0)
            out_d.append({**{k: v for k, v in d.items() if k != "requests"}, "grams": round(d["grams"], 1),
                          "hours": round(d["seconds"] / 3600, 2), "waste_g": round(d["waste_g"], 1),
                          "personal_g": round(d["personal_g"], 1), "requests_made": len(d["requests"]), "requests_new": req_n,
                          "budget_g": b.get("budget_g") or 0, "budget_h": b.get("budget_h") or 0})
        out_d.sort(key=lambda x: -x["grams"])
        out_c = [{**{k: v for k, v in c.items() if k != "requests"}, "grams": round(c["grams"], 1),
                  "hours": round(c["seconds"] / 3600, 2), "requests": len(c["requests"])}
                 for c in codes.values() if c["cost_code"] or c["project"]]
        out_c.sort(key=lambda x: -x["grams"])
        months = []
        for i in range(5, -1, -1):
            d = date.today().replace(day=1)
            y, m = d.year, d.month - i
            while m < 1:
                y, m = y - 1, m + 12
            s, e, lab = month_range(f"{y}-{m:02d}")
            g = self.db.one("SELECT COALESCE(SUM(grams),0) AS g, COALESCE(SUM(seconds),0) AS s FROM inhouse_usage"
                            " WHERE at >= ? AND at < ?", (s, e))
            months.append({"month": lab, "grams": round(g["g"], 1), "hours": round(g["s"] / 3600, 2)})
        return {"month": label, "departments": out_d, "codes": out_c,
                "total": {"grams": round(total["grams"], 1), "hours": round(total["seconds"] / 3600, 2),
                          "parts": total["parts"], "waste_g": round(total["waste_g"], 1),
                          "personal_g": round(total["personal_g"], 1), "personal_parts": total["personal_parts"]},
                "months": months}

    # ------------------------------------------------------------------ statistics
    def cost_rates(self) -> dict:
        """Internal cost estimate: filament + electricity + machine wear (shared with the filament and price pages)."""
        f = Prefs(self.db, "filament", {"default_price_per_kg": 180.0, "kwh_price": 2.5, "printer_watts": 120, "currency": "kr"}).all()
        m = Prefs(self.db, "pricing", {"machine_per_hour": 3.0}).all()
        return {"price_per_kg": float(f["default_price_per_kg"] or 0), "kwh_price": float(f["kwh_price"] or 0),
                "printer_watts": float(f["printer_watts"] or 0), "machine_per_hour": float(m["machine_per_hour"] or 0),
                "currency": f["currency"] or "kr"}

    @staticmethod
    def _cost(grams: float, seconds: float, rates: dict) -> dict:
        h = seconds / 3600
        fil = grams / 1000 * rates["price_per_kg"]
        power = h * rates["printer_watts"] / 1000 * rates["kwh_price"]
        machine = h * rates["machine_per_hour"]
        return {"filament": round(fil, 2), "power": round(power, 2), "machine": round(machine, 2),
                "total": round(fil + power + machine, 2)}

    def stats(self, days: int = 30) -> dict:
        days = max(7, min(int(days or 30), 366))
        rates = self.cost_rates()
        now = datetime.now()
        start_day = datetime(now.year, now.month, now.day).timestamp() - (days - 1) * 86400
        m_start, m_end, label = month_range()
        series = {}
        for i in range(days):
            d = date.fromtimestamp(start_day + i * 86400 + 3600).isoformat()
            series[d] = {"day": d, "requests": 0, "parts": 0, "grams": 0.0}
        for r in self.db.query("SELECT created_at FROM inhouse_requests WHERE created_at >= ?", (start_day,)):
            d = date.fromtimestamp(r["created_at"]).isoformat()
            if d in series:
                series[d]["requests"] += 1
        for u in self.db.query("SELECT at, parts, grams, outcome FROM inhouse_usage WHERE at >= ?", (start_day,)):
            d = date.fromtimestamp(u["at"]).isoformat()
            if d in series and u["outcome"] != "misprint":
                series[d]["parts"] += u["parts"]
                series[d]["grams"] = round(series[d]["grams"] + u["grams"], 1)

        rows = self.db.query("SELECT * FROM inhouse_usage WHERE at >= ? AND at < ?", (m_start, m_end))
        split = {"work": {"grams": 0.0, "seconds": 0.0, "parts": 0}, "extra": {"grams": 0.0, "seconds": 0.0, "parts": 0}}
        good = bad = 0
        for u in rows:
            if u["outcome"] == "misprint":
                bad += -u["parts"]
                good += u["parts"]
                split["extra" if u["personal"] else "work"]["parts"] += u["parts"]
                continue
            k = split["extra" if u["personal"] else "work"]
            k["grams"] += u["grams"]
            k["seconds"] += u["seconds"]
            if u["outcome"] in ("success", "manual"):
                k["parts"] += u["parts"]
                good += u["parts"]
            elif u["outcome"] in ("failed", "cancelled"):
                bad += 1
        for k in split.values():
            k["cost"] = self._cost(k["grams"], k["seconds"], rates)
            k["grams"], k["hours"] = round(k["grams"], 1), round(k["seconds"] / 3600, 2)
            del k["seconds"]
        g = split["work"]["grams"] + split["extra"]["grams"]
        h = split["work"]["hours"] + split["extra"]["hours"]
        cost = self._cost(g, h * 3600, rates)
        came = self.db.one("SELECT COUNT(*) AS n FROM inhouse_requests WHERE created_at >= ? AND created_at < ?", (m_start, m_end))["n"]
        done = self.db.query("SELECT created_at, ready_at, decided_at FROM inhouse_requests WHERE ready_at >= ? AND ready_at < ?",
                             (m_start, m_end))
        turn = [r["ready_at"] - r["created_at"] for r in done if r["ready_at"]]
        wait = [r["decided_at"] - r["created_at"] for r in self.db.query(
            "SELECT created_at, decided_at FROM inhouse_requests WHERE decided_at >= ? AND decided_at < ?", (m_start, m_end))]
        kinds = {r["kind"]: r["n"] for r in self.db.query(
            "SELECT kind, COUNT(*) AS n FROM inhouse_requests WHERE created_at >= ? AND created_at < ? GROUP BY kind", (m_start, m_end))}
        depts = []
        for d in self.usage()["departments"]:
            depts.append({"name": d["name"], "grams": d["grams"], "hours": d["hours"], "parts": d["parts"],
                          "cost": self._cost(d["grams"], d["hours"] * 3600, rates)["total"]})
        top = self.db.query("SELECT r.title, COALESCE(p.name, r.title) AS name, SUM(r.qty) AS qty, COUNT(*) AS n"
                            " FROM inhouse_requests r LEFT JOIN inhouse_parts p ON p.id = r.part_id"
                            " WHERE r.created_at >= ? AND r.status NOT IN ('rejected','cancelled')"
                            " GROUP BY COALESCE(r.part_id, LOWER(r.title)) ORDER BY n DESC, qty DESC LIMIT 6", (start_day,))
        return {
            "month": label, "days": days, "rates": rates, "series": list(series.values()),
            "month_total": {"requests": came, "finished": len(done), "parts": good, "grams": round(g, 1), "hours": round(h, 2),
                            "cost": cost, "misprints": bad, "misprint_rate": round(bad / (good + bad), 3) if good + bad else None,
                            "avg_turnaround_h": round(sum(turn) / len(turn) / 3600, 1) if turn else None,
                            "avg_decision_h": round(sum(wait) / len(wait) / 3600, 1) if wait else None,
                            "per_day": round(came / max(1, now.day), 1)},
            "split": split, "kinds": kinds, "departments": depts,
            "top": [{"name": t_["name"], "requests": t_["n"], "qty": t_["qty"]} for t_ in top],
        }

    def usage_csv(self, month: str | None = None) -> str:
        start, end, label = month_range(month)
        rows = self.db.query(
            "SELECT u.at, u.grams, u.seconds, u.parts, u.outcome, u.personal, u.cost_code, u.project, d.name AS department,"
            " d.cost_centre, r.number, r.title, r.requester FROM inhouse_usage u"
            " LEFT JOIN inhouse_departments d ON d.id = u.department_id"
            " LEFT JOIN inhouse_requests r ON r.id = u.request_id WHERE u.at >= ? AND u.at < ? ORDER BY u.at", (start, end))
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow([tr("Date"), tr("Request"), tr("What"), tr("Requested by"), tr("Department"), tr("Cost centre"),
                    tr("Cost code"), tr("Project"), tr("Parts"), tr("Filament (g)"), tr("Print hours"), tr("Result"), self.prefs.get("personal_label") or tr("Non-production")])
        for u in rows:
            w.writerow([datetime.fromtimestamp(u["at"]).strftime("%Y-%m-%d %H:%M"), f"#{u['number']}" if u["number"] else "",
                        u["title"] or "", u["requester"] or "", u["department"] or "", u["cost_centre"] or "",
                        u["cost_code"], u["project"], u["parts"], f"{u['grams']:.1f}", f"{u['seconds'] / 3600:.2f}",
                        tr({"success": "Printed", "failed": "Failed", "cancelled": "Stopped", "manual": "Entered by hand",
                            "misprint": "Misprint"}.get(u["outcome"], u["outcome"])),
                        tr("Yes") if u["personal"] else ""])
        return "﻿" + buf.getvalue()  # BOM: Excel opens Danish letters right

    # ------------------------------------------------------------------ printer events
    def _load_printing(self):
        try:
            rows = self.db.query("SELECT r.printer_id, i.tag FROM queue_runs r JOIN queue_items i ON i.id = r.item_id"
                                 " WHERE r.ended_at IS NULL AND i.tag LIKE 'inhouse:%'")
        except Exception:  # noqa: BLE001 - the queue tables exist from migration 2; be safe anyway
            rows = []
        for r in rows:
            try:
                self.printing[r["printer_id"]] = int(r["tag"][len(TAG):])
            except ValueError:
                pass

    def view_extra(self, pid: int):
        rid = self.printing.get(pid)
        if not rid:
            return None
        r = self.db.one("SELECT r.number, r.title, r.requester, r.priority, d.name AS department FROM inhouse_requests r"
                        " LEFT JOIN inhouse_departments d ON d.id = r.department_id WHERE r.id = ?", (rid,))
        if not r:
            return None
        return {"id": rid, "ref": f"#{r['number']}", "title": r["title"], "requester": r["requester"],
                "department": r["department"] or "", "priority": r["priority"]}

    def on_event(self, event: str, pid: int, data: dict):
        if event not in ("queue_item_started", "queue_item_finished", "queue_item_done"):
            return
        tag = (data or {}).get("tag") or ""
        if not tag.startswith(TAG):
            return
        try:
            rid = int(tag[len(TAG):])
        except ValueError:
            return
        r = self.db.one("SELECT * FROM inhouse_requests WHERE id = ?", (rid,))
        if not r:
            return
        if event == "queue_item_started":
            self.printing[pid] = rid
            self.manager.touch(pid)
            if r["status"] in ("queued", "approved"):
                self._set_status(rid, "printing", "Print room", self._printer_name(pid))
            elif r["status"] in DESIGN:
                self._log(rid, "Print room", "note", None, "Prototype printing on " + self._printer_name(pid))
            return
        if event == "queue_item_finished":
            if self.printing.get(pid) == rid:
                self.printing.pop(pid, None)
                self.manager.touch(pid)
            outcome = data.get("outcome") or "failed"
            grams, seconds = self._run_use(data)
            ok = outcome == "success"
            if not ok and outcome == "cancelled":
                grams *= 0.5  # stopped part way: count about half (we don't know exactly)
            self._usage(r, grams, seconds, 1 if ok else 0, outcome)
            if not ok:
                # Failed or stopped before the end: a misprint. The queue prints the copy again by itself.
                self.db.execute("UPDATE inhouse_requests SET failed_qty = failed_qty + 1 WHERE id = ?", (rid,))
                self._log(rid, "Print room", "misprint", None, "cancelled" if outcome == "cancelled" else "failed")
            if ok and r["status"] not in DESIGN:
                self.db.execute("UPDATE inhouse_requests SET done_qty = MIN(qty, done_qty + 1), updated_at = ? WHERE id = ?",
                                (time.time(), rid))
            self.changed(rid)
            return
        if event == "queue_item_done":
            left = self.queue.items(status="active", tag=tag) if self.queue else []
            if not left and r["status"] in ("designing", "visit"):
                self._set_status(rid, "prototype", "Print room", "")
            elif not left and r["status"] in ("queued", "printing", "approved"):
                if self.prefs.get("auto_release"):
                    self._set_status(rid, "ready", "Print room", self.prefs.get("pickup") or "")
                else:  # the print room checks the parts and releases them
                    self._set_status(rid, "printed", "Print room", "")

    def _run_use(self, data: dict) -> tuple[float, float]:
        grams = seconds = 0.0
        it = self.queue.item(data.get("item_id")) if (self.queue and data.get("item_id")) else None
        if it:
            grams = float(it.get("filament_g") or 0)
            seconds = float(it.get("est_time_s") or 0)
        run = self.db.one("SELECT j.started_at, j.ended_at FROM queue_runs r JOIN print_jobs j ON j.id = r.print_job_id"
                          " WHERE r.id = ?", (data.get("run_id"),)) if data.get("run_id") else None
        if run and run["ended_at"]:
            seconds = max(0.0, run["ended_at"] - run["started_at"])
        return grams, seconds

    def _printer_name(self, pid: int) -> str:
        p = self.db.get_printer(pid) if pid else None
        return p["name"] if p else ""

    # ------------------------------------------------------------------ notifications
    def _notify_print_room(self, rid: int, reply: bool = False, cancelled: bool = False):
        notify = getattr(self.state, "notify", None)
        if not notify:
            return
        r = self._row(rid)
        event = "inhouse_reply" if (reply or cancelled) else ("inhouse_urgent" if r["priority"] == "urgent" else "inhouse_request")
        notify.on_event(event, 0, {"request_id": rid, "cancelled": cancelled})

    def _notify_signup(self, pid: int):
        notify = getattr(self.state, "notify", None)
        if notify:
            notify.on_event("inhouse_signup", 0, {"person_id": pid})

    def render_signup(self, _pid, data):
        p = self.person(data.get("person_id") or 0)
        if not p or p["approval"] != "pending":
            return None
        who = " · ".join(x for x in (p["email"], p["department"]) if x)
        body = tr("{name} ({who}) wants to order on the request page. Approve or decline under Requests → Departments & people.",
                  name=p["name"], who=who)
        if p["signup_note"]:
            body += f"\n\"{p['signup_note'][:200]}\""
        return tr("New account to approve: {name}", name=p["name"]), body

    def _mail(self, person: dict, subject: str, body: str):
        """E-mail a colleague, best effort, when PrintFarm can send mail (app.state.mail)."""
        mail = getattr(self.state, "mail", None)
        to = person.get("email") or (person["login"] if "@" in person["login"] else "")
        if not mail or not to or not getattr(mail, "configured", True):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def go():
            try:
                await mail.send(to, subject, body)
            except Exception as e:  # noqa: BLE001 - a missed mail must never break an approval
                log.info("could not e-mail a colleague: %s", e)
        task = loop.create_task(go())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def render_notification(self, event: str):
        def render(_pid, data):
            try:
                r = self.request(data["request_id"])
            except (InhouseError, KeyError):
                return None
            who = " · ".join(x for x in (r["requester"], r["department"]) if x)
            if event == "inhouse_reply":
                if data.get("cancelled"):
                    return tr("Request {ref} cancelled", ref=r["ref"]), tr("{who} cancelled \"{title}\".", who=who, title=r["title"])
                last = next((e["text"] for e in reversed(r["events"]) if e["kind"] == "message"), "")
                return tr("Answer on request {ref}", ref=r["ref"]), f"{who}: {last}"[:300]
            when = tr(" Needed by {date}.", date=r["needed_by"]) if r["needed_by"] else ""
            title = tr("Urgent request: {title}", title=r["title"]) if event == "inhouse_urgent" else tr("New request: {title}", title=r["title"])
            return title, tr("{who} asks for {qty} pcs.", who=who, qty=r["qty"]) + when
        return render

    def _tell_requester(self, rid: int, status: str, text: str = ""):
        mail = getattr(self.state, "mail", None)
        if mail:
            mail.tell_colleague(rid, status, text)
        if not self.prefs.get("notify_requesters") or not self.portal_on:
            return
        r = self.db.one("SELECT r.*, p.ntfy_topic FROM inhouse_requests r LEFT JOIN inhouse_people p ON p.id = r.person_id"
                        " WHERE r.id = ?", (rid,))
        sub = self.push_of(r)
        notify = getattr(self.state, "notify", None)
        if not sub or not notify:
            return
        what = {
            "queued": tr("is approved and in the print queue"),
            "approved": tr("is approved"),
            "printing": tr("is printing now"),
            "ready": tr("is ready for pickup"),
            "question": tr("has a question for you"),
            "rejected": tr("was declined"),
            "message": tr("has a new message"),
            "visit": tr("has a visit or drop-off planned"),
            "designing": tr("is being designed"),
            "prototype": tr("has a prototype ready for you to try"),
        }.get(status)
        if not what:
            return
        title = tr("{ref} {title} {what}", ref=f"#{r['number']}", title=r["title"], what=what)
        body = text or (self.prefs.get("pickup") if status == "ready" else "") or tr("Open the request page to see more.")
        base = (self.db.one("SELECT value FROM settings WHERE key = 'notify.app_url'") or {}).get("value")
        url = (json.loads(base).rstrip("/") if base else "") + f"/request#/r/{rid}"
        msg = {"title": title, "body": body, "priority": "high" if status in ("ready", "question", "prototype", "visit") else "default",
               "url": url, "tags": ["package"] if status == "ready" else []}
        notify.spawn(self._send(notify, r["person_id"], sub, msg))

    async def _send(self, notify, person_id: int, sub: dict, msg: dict):
        from ..notify import webpush
        try:
            await notify.push(sub, msg)
        except webpush.Gone:  # they turned messages off on the phone: stop trying
            self.db.execute("UPDATE inhouse_people SET ntfy_topic = '' WHERE id = ?", (person_id,))
        except Exception as e:  # noqa: BLE001 - a missed phone message must never break a request
            log.info("could not notify a requester: %s", e)
