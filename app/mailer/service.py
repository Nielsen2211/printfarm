"""E-mail notifications.

- One mail server for the whole Spoolmill (``mail.*`` settings, secrets encrypted, never returned by /api/settings).
- Print-room people are notify channels of kind ``email``: each person picks which events they get and how
  (right away, important now + the rest in a daily summary, or only the summary). Mails are bundled and throttled so
  a busy farm doesn't flood anybody's inbox. See ``enqueue`` and ``flush``.
- Colleagues who order parts (in-house request page) only get a mail about their own request: ready for pickup,
  and (by default) a question or a declined request. ``tell_colleague``.
- ``send(to, subject, body)`` for other modules: one plain message in the same look.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..db import Database
from ..i18n import reset_language, tr, use_language
from ..prefs import Prefs
from ..settings import is_enabled
from . import templates, transport
from .transport import MailError

log = logging.getLogger(__name__)

MASK = "••••••"
SECRETS = ("password", "client_secret")
DEFAULTS = {
    "method": "",            # "" (not set up) | smtp | graph
    "preset": "",            # microsoft365 | microsoft365_smtp | gmail | relay | other
    "host": "", "port": 587, "security": "starttls", "username": "", "password": "",
    "tenant": "", "client_id": "", "client_secret": "",
    "from_addr": "", "from_name": "",
    "colleagues": True,       # mail colleagues about their own requests
    "colleague_events": ["ready", "question", "rejected", "prototype"],
    "daily_cap": 20,          # at most this many mails a day per person; the rest waits for the summary
    "reorder_seen": [],       # filament groups we already said need ordering
}
COLLEAGUE_EVENTS = ("ready", "question", "rejected", "prototype")
DELIVERY = ("instant", "important", "digest")
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

BATCH_S = 120            # wait this long for more messages, so a farm finishing five prints sends one mail
THROTTLE_S = 6 * 3600    # the same reminder about the same printer at most this often
RETRY_S = 600
MAX_TRIES = 6
JOB_EVENTS = {"print_done", "print_failed", "print_stopped", "inhouse_request", "inhouse_urgent", "inhouse_reply"}

# Which heading a message goes under in a mail with several messages.
SECTIONS = [
    ("attention", "Needs attention", {"print_failed", "printer_error", "printer_paused", "printer_offline",
                                      "plate_swap_failed", "inhouse_urgent"}),
    ("prints", "Prints", {"print_done", "print_stopped"}),
    ("supplies", "Filament and plates", {"filament_low", "filament_reorder", "plates_empty", "drying_done"}),
    ("maintenance", "Maintenance and updates", {"maintenance_due", "firmware_available", "firmware_updated"}),
    ("requests", "Requests", {"inhouse_request", "inhouse_reply", "inhouse_signup"}),
]


def valid_addresses(s: str) -> list[str]:
    out = [a.strip() for a in re.split(r"[,;\s]+", s or "") if a.strip()]
    for a in out:
        if not EMAIL_RE.match(a):
            raise ValueError(tr("{addr} is not an e-mail address", addr=a))
    return out


def next_at(hhmm: str, now: float) -> float:
    """The next time the clock shows hh:mm (local time), after ``now``."""
    h, _, m = (hhmm or "08:00").partition(":")
    d = datetime.fromtimestamp(now)
    t = d.replace(hour=int(h) % 24, minute=int(m or 0) % 60, second=0, microsecond=0)
    if t <= d:
        t += timedelta(days=1)
    return t.timestamp()


class MailService:
    def __init__(self, db: Database, manager, data_dir: Path, state):
        self.db, self.manager, self.data_dir, self.state = db, manager, Path(data_dir), state
        self.prefs = Prefs(db, "mail", DEFAULTS)
        self.graph = transport.GraphSender()
        self.transport = self._transport  # replaced in tests: async (cfg, to, subject, text, html, logo)
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._task: asyncio.Task | None = None
        self._evloop: asyncio.AbstractEventLoop | None = None
        self._has_email_col: bool | None = None

    # ------------------------------------------------------------------ settings
    def config(self) -> dict:
        """All settings with secrets decrypted."""
        return self.db.unseal(self.prefs.all(), SECRETS)

    def settings_view(self) -> dict:
        p = self.prefs.all()
        out = {k: (MASK if k in SECRETS and v else v) for k, v in p.items() if k != "reorder_seen"}
        out["configured"] = self.configured
        return out

    def update_settings(self, values: dict) -> dict:
        cur = self.config()
        new = {}
        for k, v in values.items():
            if k not in DEFAULTS or k == "reorder_seen":
                continue
            if k in SECRETS:
                if v == MASK:
                    continue
                new[k] = self.db.seal({k: v}, SECRETS)[k] if v else ""
            elif isinstance(DEFAULTS[k], str):
                new[k] = str(v or "").strip()
            else:
                new[k] = v
        merged = {**cur, **{k: v for k, v in new.items() if k not in SECRETS}}
        if merged.get("method") not in ("", "smtp", "graph"):
            raise ValueError(tr("Unknown way to send mail"))
        if merged.get("security") not in ("starttls", "ssl", "none"):
            raise ValueError(tr("Unknown security setting"))
        if merged.get("from_addr"):
            valid_addresses(merged["from_addr"])
        if "colleague_events" in new:
            new["colleague_events"] = [e for e in new["colleague_events"] if e in COLLEAGUE_EVENTS]
        if "daily_cap" in new:
            new["daily_cap"] = max(1, min(500, int(new["daily_cap"] or 20)))
        if "port" in new:
            new["port"] = max(1, min(65535, int(new["port"] or 587)))
        self.prefs.update(new)
        return self.settings_view()

    @property
    def configured(self) -> bool:
        c = self.config()
        if not c["from_addr"]:
            return False
        if c["method"] == "smtp":
            return bool(c["host"])
        if c["method"] == "graph":
            return bool(c["tenant"] and c["client_id"] and c["client_secret"])
        return False

    # ------------------------------------------------------------------ look
    def brand(self) -> dict:
        """Name, colour and logo from the request page's look (Requests -> Request page), else the farm name."""
        get = lambda k: (self.db.one("SELECT value FROM settings WHERE key = ?", (k,)) or {}).get("value")  # noqa: E731
        val = lambda k: json.loads(get(k)) if get(k) else ""  # noqa: E731
        name = val("inhouse.portal_name") or val("farm_name") or "Spoolmill"
        logo = None
        inhouse = getattr(self.state, "inhouse", None)
        p = inhouse.logo_path() if inhouse else None
        if p and p.suffix.lower() == ".png":
            try:
                logo = p.read_bytes()
            except OSError:
                logo = None
        return {"name": name, "accent": val("inhouse.portal_accent"), "logo": logo}

    def app_url(self) -> str:
        r = self.db.one("SELECT value FROM settings WHERE key = 'notify.app_url'")
        return (json.loads(r["value"]) if r else "").rstrip("/")

    # ------------------------------------------------------------------ sending
    async def _transport(self, cfg: dict, to: list[str], subject: str, text: str, html: str, logo: bytes | None):
        if cfg["method"] == "graph":
            await self.graph.send(cfg, to, subject, html, logo)
        else:
            msg = transport.build(cfg, to, subject, text, html, logo)
            await asyncio.to_thread(transport.send_smtp, cfg, msg)

    async def send_rendered(self, to: list[str], subject: str, heading: str, sections, *, intro: str = "",
                            button=None, footer: str = "", footer_link=None, show_times: bool = False) -> None:
        """Raises MailError."""
        cfg = self.config()
        if not self.configured:
            raise MailError(tr("Set up the mail server first"))
        brand = self.brand()
        text, html = templates.render({**brand, "logo": bool(brand["logo"])}, heading, sections, intro=intro,
                                      button=button, footer=footer, footer_link=footer_link, show_times=show_times)
        await self.transport(cfg, to, subject, text, html, brand["logo"])

    async def send(self, to: str, subject: str, body: str) -> bool:
        """For other modules: one plain message, best effort. Never raises."""
        try:
            addrs = valid_addresses(to)
            if not addrs or not self.configured:
                return False
            await self.send_rendered(addrs, subject, subject, [], intro=body,
                                     button=(tr("Open"), self.app_url() + "/") if self.app_url() else None)
            return True
        except (MailError, ValueError) as e:
            log.info("mail to %s not sent: %s", to, e)
            return False
        except Exception:  # noqa: BLE001
            log.exception("mail not sent")
            return False

    async def test(self, to: str) -> None:
        addrs = valid_addresses(to)
        if not addrs:
            raise ValueError(tr("Type an e-mail address"))
        await self.send_rendered(addrs, tr("Test from Spoolmill"), tr("It works"), [],
                                 intro=tr("Spoolmill can send e-mail. You'll get mails about your printers the way each "
                                          "person chose under Notifications."),
                                 footer=tr("Sent by Spoolmill."))

    # ------------------------------------------------------------------ notify channel kind "email"
    def validate(self, cfg: dict) -> None:
        valid_addresses(cfg.get("to", ""))
        if cfg.get("delivery", "instant") not in DELIVERY:
            raise ValueError(tr("Unknown delivery choice"))
        if cfg.get("digest_at") and not re.fullmatch(r"\d{1,2}:\d{2}", cfg["digest_at"]):
            raise ValueError(tr("Type the time as hh:mm"))
        if cfg.get("lang") and cfg["lang"] not in ("en", "da"):
            raise ValueError(tr("Unknown language"))

    async def send_now(self, cfg: dict, msg: dict) -> None:
        """A test message from the Notifications page: right away, one mail."""
        tok = use_language(cfg.get("lang") or None)
        try:
            item = {"title": msg["title"] if msg.get("event") != "test" else tr("Test message"), "body": msg["body"],
                    "url": msg.get("url")}
            await self.send_rendered(valid_addresses(cfg["to"]), item["title"], item["title"], [("", [{**item, "title": "", "url": None}])],
                                     button=(tr("Open Spoolmill"), msg["url"]) if msg.get("url") else None,
                                     footer=self._footer(cfg), footer_link=self._footer_link())
        except (ValueError, MailError) as e:
            from ..notify.channels import SendError
            raise SendError(str(e)) from e
        finally:
            reset_language(tok)

    def enqueue(self, ch: dict, msg: dict, quiet_until: float | None = None, now: float | None = None) -> bool:
        """Put a message in the outbox of one person. Returns False when it was dropped as a repeat."""
        now = now or time.time()
        cfg = ch["config"]
        urgent = msg.get("priority") == "high"
        event = msg.get("event") or ""
        if not urgent and event not in JOB_EVENTS and self.db.one(
                "SELECT 1 AS x FROM mail_outbox WHERE channel_id = ? AND event = ? AND IFNULL(printer_id, 0) = ? "
                "AND title = ? AND created_at > ?", (ch["id"], event, msg.get("printer_id") or 0, msg["title"], now - THROTTLE_S)):
            return False
        delivery = cfg.get("delivery") or "instant"
        digest = delivery == "digest" or (delivery == "important" and not urgent)
        if digest:
            after = next_at(cfg.get("digest_at") or "16:00", now)
        elif urgent:
            after = now
        elif quiet_until:
            after = quiet_until
        else:
            after = now + BATCH_S
        self.db.execute("INSERT INTO mail_outbox (channel_id, event, printer_id, job_id, title, body, url, urgent, digest, "
                        "created_at, send_after) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (ch["id"], event, msg.get("printer_id"), msg.get("job_id"), msg["title"], msg.get("body") or "",
                         msg.get("url"), int(urgent), int(digest), now, after))
        return True

    def pending(self, channel_id: int | None = None) -> list[dict]:
        if channel_id:
            return self.db.query("SELECT * FROM mail_outbox WHERE sent_at IS NULL AND channel_id = ? ORDER BY id", (channel_id,))
        return self.db.query("SELECT * FROM mail_outbox WHERE sent_at IS NULL ORDER BY id")

    def _sent_today(self, cid: int, now: float) -> int:
        midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return self.db.one("SELECT COUNT(*) AS n FROM notify_log WHERE channel_id = ? AND ok = 1 AND at >= ? "
                           "AND event LIKE 'mail%'", (cid, midnight))["n"]

    async def flush(self, now: float | None = None) -> int:
        """Send what is due. One mail per person with everything that is waiting. Returns mails sent."""
        now = now or time.time()
        sent = 0
        async with self._lock:
            by_ch: dict[int, list[dict]] = {}
            for r in self.pending():
                by_ch.setdefault(r["channel_id"], []).append(r)
            notify = getattr(self.state, "notify", None)
            for cid, rows in by_ch.items():
                due = [r for r in rows if r["send_after"] <= now]
                if not due:
                    continue
                ch = notify.get_channel(cid, raw=True) if notify else None
                if not ch or ch["kind"] != "email" or not ch["enabled"]:
                    self.db.execute("DELETE FROM mail_outbox WHERE channel_id = ? AND sent_at IS NULL", (cid,))
                    continue
                cfg = ch["config"]
                digest = any(r["digest"] for r in due)
                batch = rows if digest else [r for r in rows if not r["digest"]]
                urgent = any(r["urgent"] for r in batch)
                if not digest and not urgent and self._sent_today(cid, now) >= int(self.prefs.get("daily_cap") or 20):
                    later = next_at(cfg.get("digest_at") or "16:00", now)
                    self.db.execute(f"UPDATE mail_outbox SET digest = 1, send_after = ? WHERE id IN ({','.join('?' * len(batch))})",
                                    (later, *[r["id"] for r in batch]))
                    continue
                ok, err, subject = await self._send_batch(cfg, batch, digest, now)
                ids = [r["id"] for r in batch]
                marks = ",".join("?" * len(ids))
                if ok:
                    self.db.execute(f"UPDATE mail_outbox SET sent_at = ? WHERE id IN ({marks})", (now, *ids))
                    sent += 1
                else:
                    self.db.execute(f"UPDATE mail_outbox SET tries = tries + 1, send_after = ? WHERE id IN ({marks})",
                                    (now + RETRY_S, *ids))
                    self.db.execute(f"UPDATE mail_outbox SET sent_at = -1 WHERE tries >= ? AND id IN ({marks})", (MAX_TRIES, *ids))
                event = "mail_digest" if digest else ("mail" if len(batch) == 1 else "mail_batch")
                body = batch[0]["body"] if len(batch) == 1 else tr("{n} messages in one mail", n=len(batch))
                self.db.execute("INSERT INTO notify_log (at, channel_id, event, title, body, ok, error) VALUES (?,?,?,?,?,?,?)",
                                (now, cid, event, subject, body, int(ok), err))
            self.db.execute("DELETE FROM mail_outbox WHERE sent_at IS NOT NULL AND created_at < ?", (now - 7 * 86400,))
        return sent

    async def _send_batch(self, cfg: dict, batch: list[dict], digest: bool, now: float) -> tuple[bool, str | None, str]:
        tok = use_language(cfg.get("lang") or None)
        subject = ""
        try:
            name = self.brand()["name"]
            single = len(batch) == 1 and not digest
            items = [{"title": r["title"], "body": r["body"], "url": r["url"], "at": r["created_at"], "event": r["event"],
                      "facts": self._facts(r, full=single, next_up=not digest)} for r in batch]
            url = self.app_url()
            button = (tr("Open Spoolmill"), url + "/") if url else None
            if single:
                it = items[0]
                subject = it["title"]
                # the heading already says it: the message below shows only the words and the facts
                sections = [("", [{**it, "title": "", "url": None}])]
                heading, intro = it["title"], ""
                if it["url"]:
                    button = (tr("Open the printer") if batch[0]["printer_id"] else tr("Open Spoolmill"), it["url"])
            else:
                if digest:
                    subject = tr("Daily summary from {name}, {date}", name=name, date=templates.fmt_date(now))
                else:
                    subject = tr("{n} updates from {name}", n=len(items), name=name)
                heading = subject
                sections = self._group(items)
                intro = self._summary_line(items) if digest else ""
            await self.send_rendered(valid_addresses(cfg["to"]), subject, heading, sections, intro=intro, button=button,
                                     footer=self._footer(cfg), footer_link=self._footer_link(), show_times=len(items) > 1 or digest)
            return True, None, subject
        except (MailError, ValueError) as e:
            return False, str(e), subject or tr("E-mail")
        except Exception as e:  # noqa: BLE001
            log.exception("mail failed")
            return False, tr("Unexpected error: {error}", error=e.__class__.__name__), subject or tr("E-mail")
        finally:
            reset_language(tok)

    @staticmethod
    def _group(items: list[dict]) -> list[tuple[str, list[dict]]]:
        out = []
        used = set()
        for _key, title, events in SECTIONS:
            part = [it for it in items if it["event"] in events]
            if part:
                out.append((tr(title), part))
                used.update(id(it) for it in part)
        rest = [it for it in items if id(it) not in used]
        if rest:
            out.append((tr("Other") if out else "", rest))
        return out

    @staticmethod
    def _summary_line(items: list[dict]) -> str:
        ev = [it["event"] for it in items]
        parts = []
        if (n := ev.count("print_done")):
            parts.append(tr("{n} prints done", n=n))
        if (n := ev.count("print_failed")):
            parts.append(tr("{n} failed", n=n))
        if (n := sum(1 for e in ev if e in ("printer_error", "printer_paused", "plate_swap_failed"))):
            parts.append(tr("{n} printer problems", n=n))
        if not parts:
            return tr("{n} messages since the last summary.", n=len(items))
        return ", ".join(parts) + "."

    def _footer(self, cfg: dict) -> str:
        if self.app_url():  # the link after it says where to change it
            return tr("Sent by Spoolmill to {to}.", to=cfg.get("to", ""))
        return tr("Sent by Spoolmill to {to}. Change what you get under Notifications.", to=cfg.get("to", ""))

    def _footer_link(self) -> tuple[str, str] | None:
        url = self.app_url()
        return (tr("Change what you get"), url + "/#/notify") if url else None

    def _facts(self, row: dict, full: bool = True, next_up: bool = True) -> list[tuple[str, str]]:
        """Key facts about the print a message is about, looked up when the mail is sent (so the filament used is
        known): printer, file, print time, filament, and what the printer prints next. ``full``: a mail with one
        message; in a bundle only the facts that aren't in the message already. ``next_up``: not in the daily summary,
        where "next" would be hours old. Never raises."""
        try:
            jid = row.get("job_id")
            if not jid:
                return []
            job = self.db.one("SELECT * FROM print_jobs WHERE id = ?", (jid,))
            if not job:
                return []
            out = []
            if full:
                p = self.db.get_printer(job["printer_id"]) if job["printer_id"] else None
                if p:
                    name, model = p["name"], (p.get("model") or "").strip()
                    # the model too, unless the name already says it ("Prusa MK4" named "Prusa MK4 #2")
                    out.append((tr("Printer"), f"{name} ({model})" if model and model.lower() not in name.lower() else name))
                    if (p.get("group_name") or "").strip():
                        out.append((tr("Placement"), p["group_name"].strip()))
                if job["name"]:
                    out.append((tr("File"), job["name"]))
                if job["ended_at"] and job["started_at"]:
                    out.append((tr("Print time"), templates.fmt_dur(job["ended_at"] - job["started_at"])))
            grams = self._grams(jid)
            if grams:
                out.append((tr("Filament"), tr("{g} g", g=round(grams))))
            if full:
                for sp in self._spools(jid):
                    out.append((tr("Spool"), sp))
            if next_up and row.get("event") == "print_done" and job["printer_id"]:
                nxt = self._next_on(job["printer_id"])
                if nxt:
                    out.append((tr("Next on this printer"), nxt))
            return out
        except Exception:  # noqa: BLE001
            log.exception("mail facts")
            return []

    def _grams(self, job_id: int) -> float:
        r = self.db.one("SELECT SUM(grams) AS g FROM filament_usage WHERE job_id = ?", (job_id,))
        if r and r["g"]:
            return float(r["g"])
        try:
            m = self.db.one("SELECT est_grams FROM filament_job_meta WHERE job_id = ?", (job_id,))
            return float(sum(json.loads(m["est_grams"] or "[]"))) if m else 0.0
        except Exception:  # noqa: BLE001  (table missing or odd data)
            return 0.0

    def _spools(self, job_id: int) -> list[str]:
        """The spools the print used, with what is left on each and where a spare is kept."""
        try:
            rows = self.db.query("SELECT DISTINCT s.* FROM filament_usage u JOIN filament_spools s ON s.id = u.spool_id "
                                 "WHERE u.job_id = ? ORDER BY s.id", (job_id,))
        except Exception:  # noqa: BLE001  (filament module off)
            return []
        out = []
        for s in rows:
            mat, color = s["material"] or "", s["color_name"] or ""
            if mat and mat.lower() in color.lower():
                mat = ""
            label = " ".join(x for x in (s["brand"], mat, color) if x) or f"#{s['id']}"
            out.append(tr("{spool}, {left} g left", spool=label, left=max(0, round(s["remaining_g"]))))
        return out

    def _next_on(self, pid: int) -> str | None:
        queue = getattr(self.state, "queue", None)
        if not queue:
            return None
        nxt = ((queue.upcoming().get("printers") or {}).get(pid) or {}).get("next")
        return nxt["name"] if nxt else None

    # ------------------------------------------------------------------ colleagues (in-house request page)
    def _email_col(self) -> bool:
        if self._has_email_col is None:
            cols = {c["name"] for c in self.db.query("PRAGMA table_info(inhouse_people)")}
            self._has_email_col = "email" in cols
        return self._has_email_col

    def colleague_address(self, person: dict) -> str:
        if self._email_col() and (person.get("email") or "").strip():
            return person["email"].strip()
        login = (person.get("login") or "").strip()
        return login if EMAIL_RE.match(login) else ""

    def colleague_wants(self, person_id: int) -> bool:
        r = self.db.one("SELECT mail_off FROM mail_colleague_prefs WHERE person_id = ?", (person_id,))
        return not (r and r["mail_off"])

    def set_colleague(self, person: dict, on: bool | None = None, email: str | None = None) -> None:
        if on is not None:
            self.db.execute("INSERT INTO mail_colleague_prefs (person_id, mail_off) VALUES (?, ?) "
                            "ON CONFLICT(person_id) DO UPDATE SET mail_off = excluded.mail_off", (person["id"], int(not on)))
        if email is not None and self._email_col():
            email = email.strip()
            if email:
                valid_addresses(email)
            self.db.execute("UPDATE inhouse_people SET email = ? WHERE id = ?", (email[:200], person["id"]))

    def colleague_view(self, person: dict) -> dict:
        inhouse = getattr(self.state, "inhouse", None)
        st = self.prefs.all()
        return {"available": bool(self.configured and st["colleagues"] and st["colleague_events"]),
                "address": self.colleague_address(person), "can_edit": self._email_col(),
                "on": self.colleague_wants(person["id"]), "events": st["colleague_events"],
                "portal": bool(inhouse and inhouse.portal_on)}

    def tell_colleague(self, rid: int, status: str, text: str = "") -> None:
        """Called by the in-house module when a request changes. Sends in the background."""
        st = self.prefs.all()
        inhouse = getattr(self.state, "inhouse", None)
        if not (inhouse and inhouse.portal_on and st["colleagues"] and status in st["colleague_events"] and self.configured):
            return
        r = self.db.one("SELECT * FROM inhouse_requests WHERE id = ?", (rid,))
        if not r or not r["person_id"]:
            return
        p = self.db.one("SELECT * FROM inhouse_people WHERE id = ?", (r["person_id"],))
        if not p or not p["active"] or not self.colleague_wants(p["id"]):
            return
        addr = self.colleague_address(p)
        if not addr:
            return
        self._spawn(self._tell(addr, p, r, status, text))

    def _spawn(self, coro) -> None:
        """Run in the background, also when called from a plain (thread-pool) API handler."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            if self._evloop and self._evloop.is_running():
                asyncio.run_coroutine_threadsafe(coro, self._evloop)
            else:
                coro.close()

    def colleague_mail(self, p: dict, r: dict, status: str, text: str) -> dict:
        title, ref = r["title"], f"#{r['number']}"
        pickup = ""
        if status == "ready":
            pr = self.db.one("SELECT value FROM settings WHERE key = 'inhouse.pickup'")
            pickup = json.loads(pr["value"]) if pr else ""
        heading, intro = {
            "ready": (tr("Your part is ready: {title}", title=title),
                      tr("Hi {name}, your request {ref} is printed and ready for pickup.", name=p["name"], ref=ref)),
            "question": (tr("A question about your request: {title}", title=title),
                         tr("Hi {name}, the print room has a question about your request {ref}. Answer on the request page.",
                            name=p["name"], ref=ref)),
            "rejected": (tr("Your request was declined: {title}", title=title),
                         tr("Hi {name}, the print room declined your request {ref}.", name=p["name"], ref=ref)),
            "prototype": (tr("A prototype is ready to try: {title}", title=title),
                          tr("Hi {name}, a first version of {ref} is ready. Try it and tell us if it fits.", name=p["name"], ref=ref)),
        }[status]
        lines = []
        if pickup:
            lines.append({"title": tr("Where to pick it up"), "body": pickup})
        if text and text != pickup:
            lines.append({"title": tr("Message from the print room") if status != "rejected" else tr("Reason"), "body": text})
        lines.append({"title": tr("Quantity"), "body": str(r["qty"])})
        url = self.app_url()
        return {"subject": heading, "heading": heading, "intro": intro, "sections": [("", lines)],
                "button": (tr("Answer") if status == "question" else tr("See your request"), f"{url}/request#/r/{r['id']}") if url else None,
                "footer": tr("You get this e-mail because you ordered a part from the print room. "
                             "You can turn these mails off on the request page under Me.")}

    async def _tell(self, addr: str, p: dict, r: dict, status: str, text: str):
        m = self.colleague_mail(p, r, status, text)
        try:
            await self.send_rendered([addr], m["subject"], m["heading"], m["sections"], intro=m["intro"],
                                     button=m["button"], footer=m["footer"])
        except Exception as e:  # noqa: BLE001 - a missed mail must never break a request
            log.info("could not mail a colleague: %s", e)

    # ------------------------------------------------------------------ filament to order
    def check_reorder(self) -> None:
        """Say once when a filament (material + colour) drops below the number of spare spools you want."""
        fil = getattr(self.state, "filament", None)
        if not fil or not is_enabled(self.db, "filament"):
            return
        try:
            stock = fil.stock()
        except Exception:  # noqa: BLE001
            return
        need = {f"{g['material']}|{g['color_name']}": g for g in stock if g.get("to_buy", 0) > 0}
        seen = set(self.prefs.get("reorder_seen") or [])
        new = [need[k] for k in need if k not in seen]
        if set(need) != seen:
            self.prefs.update({"reorder_seen": sorted(need)})
        if new:
            self.manager.events.emit("filament_reorder", 0, {"items": [
                {"material": g["material"], "color_name": g["color_name"], "to_buy": g["to_buy"], "spare": g["spare"]}
                for g in new]})

    @staticmethod
    def render_reorder(_pid, data):
        items = data.get("items") or []
        if not items:
            return None
        what = ", ".join(tr("{n} × {what}", n=i["to_buy"], what=" ".join(x for x in (i["material"], i["color_name"]) if x))
                         for i in items)
        return tr("Time to order filament"), tr("Order: {what}. You have fewer spare spools than you wanted.", what=what)

    # ------------------------------------------------------------------ background
    async def start(self):
        self._evloop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def _loop(self):
        n = 0
        while True:
            try:
                await self.flush()
                if n % 30 == 0:
                    self.check_reorder()
            except Exception:  # noqa: BLE001
                log.exception("mail loop")
            n += 1
            await asyncio.sleep(20)
