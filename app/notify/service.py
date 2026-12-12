"""Phone notifications: turns printer and filament events into messages and sends them to every
channel that wants that kind of event, with quiet hours and a short duplicate guard."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta

import httpx

from ..db import Database
from ..prefs import Prefs
from ..vault import is_encrypted
from ..i18n import current_language, tr
from . import channels, webpush

log = logging.getLogger(__name__)

# event key -> (urgent, on by default)
EVENTS: dict[str, tuple[bool, bool]] = {
    "print_done": (False, True),
    "print_failed": (True, True),
    "print_stopped": (False, False),
    "printer_error": (True, True),
    "printer_paused": (False, True),
    "printer_offline": (False, False),
    "print_offline": (True, True),
    "filament_low": (False, True),
    "drying_done": (False, True),
}
DEFAULT_EVENTS = [k for k, (_, on) in EVENTS.items() if on]

DEFAULTS = {
    "quiet_enabled": False,
    "quiet_start": "22:00",
    "quiet_end": "07:00",
    "app_url": "",  # e.g. http://spoolmill.local:8000 -> notifications get a link to the printer
}

MASK = "••••••"
DUP_WINDOW_S = 60


def _fmt_dur(s: float | None) -> str:
    if not s:
        return ""
    s = int(s)
    h, m = s // 3600, (s % 3600) // 60
    return tr("{h}h {m}m", h=h, m=m) if h else f"{m}m"


def _plain_alert(state) -> str | None:
    """'Filament ran out. AMS A, slot 2 is out of filament. Put a new spool in AMS A, slot 2.' for an explained printer code."""
    real = [a for a in (getattr(state, "alerts", None) or []) if not a.get("harmless")]
    if not real:
        return None
    a = real[0].get(current_language()) or real[0]["en"]
    return " ".join([a["title"].rstrip(".") + ".", a["text"]] + list(a.get("steps") or [])[:1])


def in_quiet_hours(now: datetime, start: str, end: str) -> bool:
    def mins(x: str) -> int:
        h, _, m = x.partition(":")
        return int(h) * 60 + int(m or 0)
    n, a, b = now.hour * 60 + now.minute, mins(start), mins(end)
    if a == b:
        return False
    return a <= n < b if a < b else (n >= a or n < b)


def next_clock(hhmm: str, now: datetime) -> float:
    """Timestamp of the next hh:mm after ``now`` (local time)."""
    h, _, m = hhmm.partition(":")
    t = now.replace(hour=int(h) % 24, minute=int(m or 0) % 60, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return t.timestamp()


class NotifyService:
    def __init__(self, db: Database, manager):
        self.db = db
        self.manager = manager
        self.prefs = Prefs(db, "notify", DEFAULTS)
        self._recent: dict[tuple, float] = {}
        self._tasks: set[asyncio.Task] = set()
        self.loop: asyncio.AbstractEventLoop | None = None  # set at start-up (main.lifespan)
        self.sender = channels.send  # replaced in tests
        self.push_post = webpush.send  # replaced in tests
        self._renderers: dict = {}
        self.handlers: dict = {}  # kind -> object with validate(cfg), enqueue(ch, msg, quiet_until), send_now(cfg, msg)
        # ntfy is no longer offered (2026-12): old ntfy recipients are switched off so nothing is sent there
        self.db.execute("UPDATE notify_channels SET enabled = 0 WHERE kind = 'ntfy' AND enabled = 1")
        for r in self.db.query("SELECT id, kind, config FROM notify_channels"):  # encrypt tokens stored in plain text
            stored = json.loads(r["config"])
            if any(v and not is_encrypted(v) for k, v in stored.items() if k in channels.KINDS.get(r["kind"], {}).get("secret", [])):
                self.db.execute("UPDATE notify_channels SET config = ? WHERE id = ?", (self._sealed(r["kind"], stored), r["id"]))

    # ---- events from other modules -------------------------------------
    def register_event(self, key: str, urgent: bool = False, default: bool = True, render=None, tags=None):
        """Let another module send its own notification kind.

        ``render(printer_id, data) -> (title, body) | None`` turns the module's bus event ``key`` into a message.
        The first time a default-on kind appears it is switched on for the channels that already exist, so
        nobody misses it because they set up notifications before the module existed."""
        EVENTS[key] = (urgent, default)
        if default and key not in DEFAULT_EVENTS:
            DEFAULT_EVENTS.append(key)
        if render:
            self._renderers[key] = (render, tags or [])
        seen = self.db.one("SELECT value FROM settings WHERE key = 'notify.known_events'")
        known = json.loads(seen["value"]) if seen else None
        if known is None:  # first run with this feature: remember what existed already
            known = [k for k in EVENTS if k != key] if self.db.one("SELECT 1 AS x FROM notify_channels") else list(EVENTS)
        if key not in known:
            if default:
                for r in self.db.query("SELECT id, events FROM notify_channels"):
                    evs = json.loads(r["events"])
                    if key not in evs:
                        self.db.execute("UPDATE notify_channels SET events = ? WHERE id = ?", (json.dumps(evs + [key]), r["id"]))
            known.append(key)
        self.db.execute("INSERT INTO settings (key, value) VALUES ('notify.known_events', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (json.dumps(known),))

    def add_handler(self, kind: str, handler):
        """Let another module deliver a channel kind itself (e-mail: bundled into fewer mails)."""
        self.handlers[kind] = handler

    # ---- channels ----------------------------------------------------
    def _view(self, r: dict) -> dict:
        cfg = json.loads(r["config"])
        secret = channels.KINDS.get(r["kind"], {}).get("secret", [])
        return {"id": r["id"], "kind": r["kind"], "name": r["name"], "enabled": bool(r["enabled"]),
                "events": json.loads(r["events"]),
                "config": {k: (MASK if k in secret and v else v) for k, v in cfg.items()}}

    def list_channels(self) -> list[dict]:
        return [self._view(r) for r in self.db.query("SELECT * FROM notify_channels ORDER BY id")]

    def get_channel(self, cid: int, raw: bool = False) -> dict | None:
        r = self.db.one("SELECT * FROM notify_channels WHERE id = ?", (cid,))
        if not r:
            return None
        if raw:
            r = dict(r)
            r["config"], r["events"] = self._config(r), json.loads(r["events"])
            return r
        return self._view(r)

    def _config(self, r: dict) -> dict:
        """The stored config with its secrets decrypted."""
        return self.db.unseal(json.loads(r["config"]), channels.KINDS.get(r["kind"], {}).get("secret", []))

    def _sealed(self, kind: str, cfg: dict) -> str:
        return json.dumps(self.db.seal(cfg, channels.KINDS.get(kind, {}).get("secret", [])))

    def _clean(self, kind: str, config: dict, events: list[str] | None, old: dict | None = None) -> tuple[dict, list]:
        spec = channels.KINDS.get(kind)
        if not spec:
            raise ValueError(tr("Unknown type: {kind}", kind=kind))
        cfg = {}
        for k in spec["required"] + spec["optional"]:
            v = str(config.get(k) or "").strip()
            if v == MASK and old:
                v = old.get(k, "")
            if v:
                cfg[k] = v
        if kind == "push":
            try:
                cfg.update(webpush.clean_subscription(cfg))
            except ValueError as e:
                raise ValueError(tr("This browser can't receive messages from Spoolmill.")) from e
        missing = [k for k in spec["required"] if not cfg.get(k)]
        if missing:
            raise ValueError(tr("Fill in all fields"))
        if kind in self.handlers:
            self.handlers[kind].validate(cfg)
        evs = [e for e in (events if events is not None else DEFAULT_EVENTS) if e in EVENTS]
        return cfg, evs

    def add_channel(self, kind: str, name: str, config: dict, events: list[str] | None = None, enabled: bool = True) -> int:
        cfg, evs = self._clean(kind, config, events)
        if kind == "push":  # the same phone pressing "Turn on" again updates its recipient instead of adding one more
            for r in self.db.query("SELECT * FROM notify_channels WHERE kind = 'push'"):
                if json.loads(r["config"]).get("endpoint") == cfg["endpoint"]:
                    self.db.execute("UPDATE notify_channels SET config = ?, enabled = 1 WHERE id = ?", (self._sealed(kind, cfg), r["id"]))
                    return r["id"]
        return self.db.execute(
            "INSERT INTO notify_channels (kind, name, config, events, enabled, created_at) VALUES (?,?,?,?,?,?)",
            (kind, name.strip() or kind, self._sealed(kind, cfg), json.dumps(evs), int(enabled), time.time()))

    def update_channel(self, cid: int, kind: str, name: str, config: dict, events: list[str] | None, enabled: bool):
        old = self.get_channel(cid, raw=True)
        if not old:
            raise LookupError(tr("Recipient not found"))
        cfg, evs = self._clean(kind, config, events, old["config"] if old["kind"] == kind else None)
        self.db.execute("UPDATE notify_channels SET kind=?, name=?, config=?, events=?, enabled=? WHERE id=?",
                        (kind, name.strip() or kind, self._sealed(kind, cfg), json.dumps(evs), int(enabled), cid))

    def delete_channel(self, cid: int):
        self.db.execute("DELETE FROM notify_channels WHERE id = ?", (cid,))

    def log(self, limit: int = 50) -> list[dict]:
        return self.db.query("SELECT l.*, c.name AS channel_name FROM notify_log l "
                             "LEFT JOIN notify_channels c ON c.id = l.channel_id ORDER BY l.id DESC LIMIT ?", (limit,))

    # ---- sending -----------------------------------------------------
    async def deliver(self, ch: dict, msg: dict) -> tuple[bool, str | None]:
        err = None
        try:
            if ch["kind"] == "push":
                await self.push(ch["config"], msg)
            elif ch["kind"] in self.handlers:
                await self.handlers[ch["kind"]].send_now(ch["config"], msg)
            else:
                await self.sender(ch["kind"], ch["config"], msg)
        except channels.SendError as e:
            err = str(e)
        except webpush.Gone:
            err = tr("Messages were turned off on this device. Turn them on again under Notifications on the device.")
            self.db.execute("UPDATE notify_channels SET enabled = 0 WHERE id = ?", (ch["id"],))
        except Exception as e:  # noqa: BLE001
            log.exception("notification failed")
            err = tr("Unexpected error: {error}", error=e.__class__.__name__)
        self.db.execute("INSERT INTO notify_log (at, channel_id, event, title, body, ok, error) VALUES (?,?,?,?,?,?,?)",
                        (time.time(), ch["id"], msg["event"], msg["title"], msg["body"], int(err is None), err))
        self.db.execute("DELETE FROM notify_log WHERE id <= (SELECT MAX(id) - 500 FROM notify_log)")
        return err is None, err

    def spawn(self, coro) -> None:
        """Run a send in the background, also when called from a plain (thread-pool) API handler."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            if self.loop and self.loop.is_running():
                asyncio.run_coroutine_threadsafe(coro, self.loop)
            else:
                coro.close()

    async def push(self, sub: dict, msg: dict):
        """Web Push to one browser. Raises webpush.Gone when the subscription is dead, SendError on other failures."""
        try:
            async with httpx.AsyncClient(timeout=channels.TIMEOUT) as client:
                r = await self.push_post(self.db, sub, msg, client)
        except httpx.HTTPError as e:
            raise channels.SendError(tr("Couldn't reach the service: {error}", error=e.__class__.__name__)) from e
        except ValueError as e:
            raise channels.SendError(tr("This browser can't receive messages from Spoolmill.")) from e
        if r.status_code >= 400:
            raise channels.SendError(tr("The service answered {code}: {text}", code=r.status_code, text=r.text[:200]))

    async def test(self, cid: int) -> tuple[bool, str | None]:
        ch = self.get_channel(cid, raw=True)
        if not ch:
            raise LookupError(tr("Recipient not found"))
        return await self.deliver(ch, {"event": "test", "title": "Spoolmill", "priority": "default",
                                       "body": tr("It works! You'll get messages here when your prints are done or fail."),
                                       "url": self._url(None), "tags": ["white_check_mark"]})

    def notify(self, event: str, title: str, body: str, printer_id: int | None = None, now: datetime | None = None,
               unless: str | None = None, job_id: int | None = None):
        """``unless``: skip recipients that also get that event (it already told them the same thing)."""
        urgent = EVENTS.get(event, (False, False))[0]
        key = (event, printer_id, title)
        t = time.time()
        if t - self._recent.get(key, 0) < DUP_WINDOW_S:
            return
        self._recent[key] = t
        self._recent[(event, printer_id)] = t
        p = self.prefs.all()
        quiet = p["quiet_enabled"] and not urgent and in_quiet_hours(now or datetime.now(), p["quiet_start"], p["quiet_end"])
        msg = {"event": event, "title": title, "body": body, "priority": "high" if urgent else "default",
               "url": self._url(printer_id), "printer_id": printer_id, "job_id": job_id,
               "tags": {"print_done": ["white_check_mark"], "print_failed": ["x"], "printer_error": ["warning"],
                        "printer_paused": ["pause_button"], "filament_low": ["spool_of_thread"],
                        "drying_done": ["fire"], "print_offline": ["warning"]}.get(event, self._renderers.get(event, (None, []))[1])}
        for r in self.db.query("SELECT * FROM notify_channels WHERE enabled = 1"):
            evs = json.loads(r["events"])
            if event not in evs or (unless and unless in evs):
                continue
            ch = {**r, "config": self._config(r)}
            if r["kind"] in self.handlers:
                # e-mail waits until quiet hours end instead of being dropped
                until = next_clock(p["quiet_end"], (now or datetime.now())) if quiet else None
                self.handlers[r["kind"]].enqueue(ch, msg, until)
                continue
            if quiet:
                continue
            try:
                task = asyncio.get_running_loop().create_task(self.deliver(ch, msg))
            except RuntimeError:
                continue  # no event loop (e.g. called from a plain thread in tests)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def _url(self, printer_id: int | None) -> str | None:
        base = (self.prefs.get("app_url") or "").rstrip("/")
        if not base:
            return None
        return f"{base}/#/p/{printer_id}" if printer_id else base + "/"

    # ---- events → messages -----------------------------------------
    def on_event(self, event: str, pid: int, data: dict):
        if event in self._renderers:
            render, _ = self._renderers[event]
            msg = render(pid, data)
            if msg:
                self.notify(event, msg[0], msg[1], pid or None)
            return
        name = self._printer_name(pid)
        if event == "job_finished":
            job = self.db.one("SELECT * FROM print_jobs WHERE id = ?", (data.get("job_id"),)) if data.get("job_id") else None
            what = data.get("name") or (job and job["name"]) or tr("The print")
            dur = _fmt_dur(job["ended_at"] - job["started_at"]) if job and job["ended_at"] else ""
            outcome = data.get("outcome")
            if outcome == "success":
                body = tr("{what} is done after {dur}. Take the print off the plate.", what=what, dur=dur) if dur else \
                    tr("{what} is done. Take the print off the plate.", what=what)
                self.notify("print_done", tr("{name}: done ✓", name=name), body, pid, job_id=data.get("job_id"))
            elif outcome == "failed":
                rt = getattr(self.manager, "printers", {}).get(pid)
                err = (_plain_alert(rt.state) or rt.state.error) if rt else None
                prog = rt.state.progress if rt else None
                where = tr(" at {p}%", p=round(prog)) if prog else ""
                self.notify("print_failed", tr("{name}: print failed", name=name),
                            tr("{what} failed{where}.", what=what, where=where) + (f" {err.rstrip('.')}." if err else "") + " " + tr("Check the printer."), pid,
                            job_id=data.get("job_id"))
            elif outcome == "cancelled":
                self.notify("print_stopped", tr("{name}: print stopped", name=name), tr("{what} was stopped.", what=what), pid,
                            job_id=data.get("job_id"))
        elif event == "state_changed":
            new, old = data.get("new"), data.get("old")
            rt = getattr(self.manager, "printers", {}).get(pid)
            err = rt.state.error if rt else None
            plain = _plain_alert(rt.state) if rt else None
            if plain:
                err = plain
            if new == "error":
                if time.time() - self._recent.get(("print_failed", pid), 0) < DUP_WINDOW_S:
                    return  # the failed print already told the user
                self.notify("printer_error", tr("{name}: error", name=name), err or tr("The printer reports an error."), pid)
            elif new == "paused":
                self.notify("printer_paused", tr("{name}: paused", name=name),
                            (err.rstrip(".") + ". " if err else "") + tr("The printer is waiting for you (e.g. filament or a pause)."), pid)
            elif new == "offline" and old in ("preparing", "printing", "paused"):
                self.notify("print_offline", tr("{name}: offline during a print", name=name),
                            tr("Spoolmill lost the connection to the printer while it was printing. Check the printer and the network."), pid)
                self.notify("printer_offline", tr("{name}: offline", name=name), tr("Spoolmill lost the connection to the printer."), pid,
                            unless="print_offline")
            elif new == "offline" and old not in (None, "offline"):
                self.notify("printer_offline", tr("{name}: offline", name=name), tr("Spoolmill lost the connection to the printer."), pid)
        elif event == "filament_low":
            left = data.get("remaining_g")
            where = f" ({data['slot_label']})" if data.get("slot_label") else ""
            self.notify("filament_low", tr("{name}: filament almost empty", name=name),
                        tr("{spool}{where} has {left} g left. Fetch a new spool.", spool=data.get("label") or tr("The spool"), where=where, left=left), pid)
        elif event == "drying_done":
            self.notify("drying_done", tr("Drying done"), tr("{spool} is dried and ready.", spool=data.get("label") or tr("The spool")), None)

    def _printer_name(self, pid: int) -> str:
        if not pid:
            return "Spoolmill"
        p = self.db.get_printer(pid)
        return p["name"] if p else f"Printer {pid}"
