"""Maintenance reminders per printer, maintenance mode and the maintenance log.

Public Python API: ``app.state.maintenance`` is a MaintenanceService.

    summary(printer_id) -> dict      the short view also sent live as printer_view["maintenance"]
    in_mode(printer_id) -> bool

Events on ``manager.events``:
    maintenance_due   {task_id, name}       a task became due (once, until it is done)
    maintenance_mode  {on, note}            a printer went into / out of maintenance mode

While a printer is in maintenance mode (or, if the "block when overdue" setting is on, has an overdue task) it
takes no new prints: the module registers a start guard with the manager, so the queue and "Start print" both
respect it. A print already running finishes normally.
"""
from __future__ import annotations

import asyncio
import logging
import time

from ..db import Database
from ..i18n import tr
from ..prefs import Prefs
from ..settings import is_enabled
from . import presets

log = logging.getLogger(__name__)

SOON = 0.9            # share of an interval after which a task shows as "soon"
CACHE_S = 30.0
CHECK_EVERY_S = 600.0

DEFAULTS = {
    "block_overdue": False,   # take a printer out of the queue while a task is overdue
    "auto_add": True,         # add the recommended tasks to new printers by themselves
}


class MaintenanceService:
    def __init__(self, db: Database, manager):
        self.db = db
        self.manager = manager
        self.prefs = Prefs(db, "maintenance", DEFAULTS)
        self._cache: dict[int, tuple[float, dict]] = {}
        self._task: asyncio.Task | None = None
        manager.events.subscribe(self.on_event)
        manager.add_start_guard(self.guard)
        manager.add_view_extra("maintenance", self.view_extra)

    # ---------------------------------------------------------------- lifecycle
    async def start(self):
        self.seed_all()
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def _loop(self):
        while True:
            try:
                self.check_due()
            except Exception:  # noqa: BLE001
                log.exception("maintenance check failed")
            await asyncio.sleep(CHECK_EVERY_S)

    @property
    def on(self) -> bool:
        return is_enabled(self.db, "maintenance")

    def changed(self, pid: int | None = None):
        if pid is None:
            self._cache.clear()
            for p in self.db.list_printers():
                self.manager.touch(p["id"])
        else:
            self._cache.pop(pid, None)
            self.manager.touch(pid)
        self.manager.broadcast({"type": "maintenance.update", "printer_id": pid})

    # ---------------------------------------------------------------- printers
    def _row(self, pid: int) -> dict:
        r = self.db.one("SELECT * FROM maint_printers WHERE printer_id = ?", (pid,))
        if r:
            return r
        self.db.execute("INSERT OR IGNORE INTO maint_printers (printer_id) VALUES (?)", (pid,))
        return self.db.one("SELECT * FROM maint_printers WHERE printer_id = ?", (pid,))

    def seed(self, pid: int, force: bool = False, quiet: bool = False) -> int:
        """Add the recommended tasks a printer does not have yet. Runs once per printer unless ``force``."""
        p = self.db.get_printer(pid)
        if not p:
            return 0
        row = self._row(pid)
        if row["seeded"] and not force:
            return 0
        have = {r["preset"] for r in self.db.query("SELECT preset FROM maint_tasks WHERE printer_id = ?", (pid,))}
        now = time.time()
        n = 0
        for t in presets.recommended(p["kind"], p["model"]):
            if t["preset"] in have:
                continue
            self._insert(pid, t, now)
            n += 1
        self.db.execute("UPDATE maint_printers SET seeded = 1 WHERE printer_id = ?", (pid,))
        if quiet:
            self._cache.pop(pid, None)
        else:
            self.changed(pid)
        return n

    def seed_all(self):
        if not self.prefs.get("auto_add"):
            return
        for p in self.db.list_printers():
            self.seed(p["id"])

    def in_mode(self, pid: int) -> bool:
        r = self.db.one("SELECT mode FROM maint_printers WHERE printer_id = ?", (pid,))
        return bool(r and r["mode"])

    def set_mode(self, pid: int, on: bool, note: str = "", done_task_ids: list[int] | None = None):
        if not self.db.get_printer(pid):
            raise LookupError(tr("Printer not found"))
        self._row(pid)
        for tid in done_task_ids or []:
            t = self.db.one("SELECT * FROM maint_tasks WHERE id = ? AND printer_id = ?", (tid, pid))
            if t:
                self.done(tid, note if not on else "")
        if on:
            self.db.execute("UPDATE maint_printers SET mode = 1, mode_since = ?, mode_note = ? WHERE printer_id = ?",
                            (time.time(), note.strip(), pid))
        else:
            self.db.execute("UPDATE maint_printers SET mode = 0, mode_since = NULL, mode_note = '' WHERE printer_id = ?", (pid,))
        self.manager.events.emit("maintenance_mode", pid, {"on": on, "note": note})
        self.changed(pid)

    def set_hours_offset(self, pid: int, hours: float):
        self._row(pid)
        self.db.execute("UPDATE maint_printers SET hours_offset = ? WHERE printer_id = ?", (max(0.0, float(hours)), pid))
        self.changed(pid)

    # ---------------------------------------------------------------- tasks
    def _insert(self, pid: int, t: dict, last_done_at: float) -> int:
        return self.db.execute(
            "INSERT INTO maint_tasks (printer_id, preset, name, how, every_hours, every_jobs, every_days, last_done_at,"
            " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (pid, t.get("preset"), t["name"], t.get("how") or "", t.get("every_hours"), t.get("every_jobs"),
             t.get("every_days"), last_done_at, time.time()))

    @staticmethod
    def _clean(t: dict) -> dict:
        name = (t.get("name") or "").strip()
        if not name:
            raise ValueError(tr("Give the task a name"))
        out = {"name": name[:120], "how": (t.get("how") or "").strip()[:1000], "preset": t.get("preset")}
        for k, cast in (("every_hours", float), ("every_jobs", int), ("every_days", int)):
            v = t.get(k)
            out[k] = cast(v) if v not in (None, "", 0) and cast(v) > 0 else None
        if not (out["every_hours"] or out["every_jobs"] or out["every_days"]):
            raise ValueError(tr("Set at least one interval: print hours, prints or days"))
        return out

    def add_task(self, pid: int, t: dict, last_done_days_ago: float | None = None) -> int:
        if not self.db.get_printer(pid):
            raise LookupError(tr("Printer not found"))
        self._row(pid)
        clean = self._clean(t)
        last = time.time() - max(0.0, float(last_done_days_ago or 0)) * 86400
        tid = self._insert(pid, clean, last)
        self.changed(pid)
        self.check_due(pid)
        return tid

    def update_task(self, tid: int, t: dict, last_done_days_ago: float | None = None):
        old = self.db.one("SELECT * FROM maint_tasks WHERE id = ?", (tid,))
        if not old:
            raise LookupError(tr("Task not found"))
        clean = self._clean({**old, **{k: v for k, v in t.items() if k != "preset"}, "preset": old["preset"]})
        last = old["last_done_at"] if last_done_days_ago is None else time.time() - max(0.0, float(last_done_days_ago)) * 86400
        self.db.execute("UPDATE maint_tasks SET name=?, how=?, every_hours=?, every_jobs=?, every_days=?, last_done_at=?,"
                        " due_notified=0 WHERE id=?",
                        (clean["name"], clean["how"], clean["every_hours"], clean["every_jobs"], clean["every_days"], last, tid))
        self.changed(old["printer_id"])
        self.check_due(old["printer_id"])

    def delete_task(self, tid: int):
        old = self.db.one("SELECT * FROM maint_tasks WHERE id = ?", (tid,))
        if not old:
            raise LookupError(tr("Task not found"))
        self.db.execute("DELETE FROM maint_tasks WHERE id = ?", (tid,))
        self.changed(old["printer_id"])

    def done(self, tid: int, note: str = "") -> dict:
        t = self.db.one("SELECT * FROM maint_tasks WHERE id = ?", (tid,))
        if not t:
            raise LookupError(tr("Task not found"))
        now = time.time()
        total = self.usage(t["printer_id"])["hours_total"]
        self.db.execute("UPDATE maint_tasks SET last_done_at = ?, due_notified = 0 WHERE id = ?", (now, tid))
        self.db.execute("INSERT INTO maint_log (printer_id, task_id, name, note, done_at, hours_total) VALUES (?,?,?,?,?,?)",
                        (t["printer_id"], tid, t["name"], (note or "").strip()[:1000], now, round(total, 1)))
        self.changed(t["printer_id"])
        return self.task_view(self.db.one("SELECT * FROM maint_tasks WHERE id = ?", (tid,)))

    def log(self, pid: int | None = None, limit: int = 100) -> list[dict]:
        where, params = ("WHERE l.printer_id = ?", [pid]) if pid else ("", [])
        return self.db.query(f"SELECT l.*, p.name AS printer_name, t.preset FROM maint_log l"
                             f" JOIN printers p ON p.id = l.printer_id LEFT JOIN maint_tasks t ON t.id = l.task_id"
                             f" {where} ORDER BY l.done_at DESC LIMIT ?", (*params, limit))

    # ---------------------------------------------------------------- usage & status
    def usage(self, pid: int, since: float = 0.0) -> dict:
        now = time.time()
        r = self.db.one("SELECT COALESCE(SUM(MAX(0, MIN(COALESCE(ended_at, ?), ?) - MAX(started_at, ?))), 0) AS secs,"
                        " COUNT(*) AS jobs FROM print_jobs WHERE printer_id = ? AND COALESCE(ended_at, ?) > ?"
                        " AND COALESCE(outcome, '') != 'cancelled'",
                        (now, now, since, pid, now, since))
        jobs = self.db.one("SELECT COUNT(*) AS n FROM print_jobs WHERE printer_id = ? AND started_at >= ?"
                           " AND COALESCE(outcome, '') != 'cancelled'", (pid, since))["n"]
        hours = max(0.0, r["secs"] / 3600)
        out = {"hours": hours, "jobs": jobs}
        if since == 0.0:
            row = self.db.one("SELECT hours_offset FROM maint_printers WHERE printer_id = ?", (pid,))
            out["hours_total"] = hours + (row["hours_offset"] if row else 0)
        return out

    def task_view(self, t: dict, now: float | None = None) -> dict:
        now = now or time.time()
        used = self.usage(t["printer_id"], t["last_done_at"])
        days = (now - t["last_done_at"]) / 86400
        parts = []
        if t["every_hours"]:
            parts.append(("hours", used["hours"] / t["every_hours"], t["every_hours"] - used["hours"]))
        if t["every_jobs"]:
            parts.append(("jobs", used["jobs"] / t["every_jobs"], t["every_jobs"] - used["jobs"]))
        if t["every_days"]:
            parts.append(("days", days / t["every_days"], t["every_days"] - days))
        unit, frac, left = max(parts, key=lambda x: x[1]) if parts else (None, 0.0, None)
        status = "due" if frac >= 1 else "soon" if frac >= SOON else "ok"
        return {
            "id": t["id"], "printer_id": t["printer_id"], "preset": t["preset"], "name": t["name"], "how": t["how"],
            "every_hours": t["every_hours"], "every_jobs": t["every_jobs"], "every_days": t["every_days"],
            "last_done_at": t["last_done_at"], "since": {"hours": round(used["hours"], 1), "jobs": used["jobs"], "days": round(days, 1)},
            "progress": round(min(frac, 9.99), 3), "status": status,
            "next": {"unit": unit, "left": round(left, 1) if left is not None else None},
        }

    def tasks(self, pid: int) -> list[dict]:
        now = time.time()
        rows = self.db.query("SELECT * FROM maint_tasks WHERE printer_id = ? ORDER BY id", (pid,))
        views = [self.task_view(t, now) for t in rows]
        return sorted(views, key=lambda v: -v["progress"])

    def summary(self, pid: int) -> dict:
        row = self.db.one("SELECT * FROM maint_printers WHERE printer_id = ?", (pid,)) or {}
        if not row.get("seeded") and self.prefs.get("auto_add"):
            self.seed(pid, quiet=True)  # printers added some other way (demo, restore) get their tasks on first look
            row = self.db.one("SELECT * FROM maint_printers WHERE printer_id = ?", (pid,)) or {}
        tasks = self.tasks(pid)
        due = [t for t in tasks if t["status"] == "due"]
        soon = [t for t in tasks if t["status"] == "soon"]
        u = self.usage(pid)
        return {
            "mode": bool(row.get("mode")), "mode_since": row.get("mode_since"), "mode_note": row.get("mode_note") or "",
            "hours_total": round(u["hours_total"], 1), "jobs_total": u["jobs"], "hours_offset": row.get("hours_offset") or 0,
            "due": len(due), "soon": len(soon), "tasks": len(tasks),
            "next": tasks[0] if tasks else None,
            "due_names": [t["name"] for t in due],
        }

    def view_extra(self, pid: int) -> dict | None:
        """Short live summary in every printer view (cached; refreshed on events)."""
        if not self.on:
            return None
        hit = self._cache.get(pid)
        now = time.time()
        if hit and now - hit[0] < CACHE_S:
            return hit[1]
        s = self.summary(pid)
        nxt = s["next"]
        small = {"mode": s["mode"], "mode_note": s["mode_note"], "mode_since": s["mode_since"], "due": s["due"],
                 "soon": s["soon"], "due_names": s["due_names"][:3], "hours_total": s["hours_total"],
                 "due_tasks": [{"id": t["id"], "name": t["name"]} for t in self.tasks(pid) if t["status"] == "due"][:3],
                 "next": {k: nxt[k] for k in ("id", "name", "status", "progress", "next")} if nxt else None}
        self._cache[pid] = (now, small)
        return small

    def guard(self, pid: int) -> str | None:
        if not self.on:
            return None
        # Fixed English texts: the view goes to every browser, which translates them with t().
        if self.in_mode(pid):
            return "In maintenance"
        if self.prefs.get("block_overdue"):
            ex = self.view_extra(pid)
            if ex and ex["due"]:
                return "Maintenance is overdue"
        return None

    def overview(self) -> dict:
        printers = []
        for p in self.db.list_printers():
            s = self.summary(p["id"])
            printers.append({"printer_id": p["id"], "name": p["name"], "model": p["model"], "kind": p["kind"],
                             "group": p["group_name"], "family": presets.FAMILIES[presets.family(p["kind"], p["model"])]["label"],
                             **{k: v for k, v in s.items() if k != "next"}, "task_list": self.tasks(p["id"])})
        return {"printers": printers, "settings": self.prefs.all(),
                "counts": {"due": sum(p["due"] for p in printers), "soon": sum(p["soon"] for p in printers),
                           "mode": sum(1 for p in printers if p["mode"])}}

    # ---------------------------------------------------------------- reminders
    def check_due(self, pid: int | None = None) -> list[int]:
        """Emit ``maintenance_due`` once for every task that has become due."""
        if not self.on:
            return []
        rows = self.db.query("SELECT * FROM maint_tasks WHERE due_notified = 0" + (" AND printer_id = ?" if pid else ""),
                             (pid,) if pid else ())
        fired = []
        for t in rows:
            v = self.task_view(t)
            if v["status"] == "due":
                self.db.execute("UPDATE maint_tasks SET due_notified = 1 WHERE id = ?", (t["id"],))
                self.manager.events.emit("maintenance_due", t["printer_id"], {"task_id": t["id"], "name": t["name"]})
                fired.append(t["id"])
                self.changed(t["printer_id"])
        return fired

    def oldest_needed(self, pid: int) -> float | None:
        """Prints after this time count towards a task (used by the data clean-up)."""
        r = self.db.one("SELECT MIN(last_done_at) AS t FROM maint_tasks WHERE printer_id = ?", (pid,))
        return r["t"] if r else None

    def on_event(self, event: str, pid: int, data: dict):
        if event == "history_pruned":
            # Old prints were deleted by the clean-up: keep their hours in the printer's total.
            hours = (data.get("seconds") or 0) / 3600
            if hours:
                self.db.execute("INSERT INTO maint_printers (printer_id) VALUES (?) ON CONFLICT(printer_id) DO NOTHING", (pid,))
                self.db.execute("UPDATE maint_printers SET hours_offset = hours_offset + ? WHERE printer_id = ?", (hours, pid))
                self._cache.pop(pid, None)
            return
        if event == "printer_added":
            if self.prefs.get("auto_add"):
                self.seed(pid)
        elif event in ("job_started", "job_finished"):
            self._cache.pop(pid, None)
            if event == "job_finished":
                self.check_due(pid)
