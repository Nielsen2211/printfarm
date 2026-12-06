"""Data retention: delete old print history, unused print files, finished queue jobs and old notification logs.

Every setting is a number of days; 0 keeps forever. A clean-up runs once a day and on demand.
Other modules take part without being edited here:

- ``add_job_keeper(fn)``: ``fn(printer_id) -> timestamp | None``; prints started after it are kept
  (maintenance keeps every print since a task was last done, so its counters stay right).
- event ``history_pruned`` {seconds, jobs} per printer after old prints were deleted (maintenance adds the
  hours to the printer's total, so "print hours" never goes down).

Camera pictures are never stored, so there is nothing to clean up for them.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Callable

from ..prefs import Prefs

log = logging.getLogger(__name__)
DAY = 86400
DEFAULTS = {
    "history_days": 0,     # print history (and the filament use and notes that belong to each print)
    "files_days": 0,       # print files in the library not printed or added for this long
    "queue_days": 90,      # finished and removed jobs in the queue's "Done" list
    "notify_days": 90,     # the list of sent notifications
    "last_run": 0.0,
    "last_result": {},
}
DAY_CHOICES = {0, 7, 14, 30, 60, 90, 180, 365, 730, 1095, 1825}


def folder_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


class RetentionService:
    def __init__(self, app, db, manager, data_dir: Path):
        self.app, self.db, self.manager = app, db, manager
        self.data_dir = Path(data_dir)
        self.prefs = Prefs(db, "retention", DEFAULTS)
        self.keepers: list[Callable[[int], float | None]] = []
        self._task: asyncio.Task | None = None

    def add_job_keeper(self, fn: Callable[[int], float | None]):
        self.keepers.append(fn)

    def settings(self) -> dict:
        p = self.prefs.all()
        return {k: p[k] for k in ("history_days", "files_days", "queue_days", "notify_days")}

    def update(self, values: dict) -> dict:
        clean = {}
        for k in ("history_days", "files_days", "queue_days", "notify_days"):
            if k in values and values[k] is not None:
                v = int(values[k])
                if v not in DAY_CHOICES:
                    raise ValueError(k)
                clean[k] = v
        self.prefs.update(clean)
        return self.settings()

    # ---------------------------------------------------------------- what would go
    def _cut(self, days: int, now: float) -> float | None:
        return now - days * DAY if days else None

    def _old_jobs(self, cutoff: float) -> list[dict]:
        rows = self.db.query("SELECT id, printer_id, started_at, ended_at, outcome FROM print_jobs"
                             " WHERE ended_at IS NOT NULL AND ended_at < ?", (cutoff,))
        keep: dict[int, float] = {}
        out = []
        for r in rows:
            pid = r["printer_id"]
            if pid not in keep:
                ts = [t for t in (fn(pid) for fn in self.keepers) if t]
                keep[pid] = min(ts) if ts else float("inf")
            if r["ended_at"] < keep[pid]:
                out.append(r)
        return out

    def _old_files(self, cutoff: float) -> list[dict]:
        if getattr(self.app.state, "library", None) is None:
            return []
        return self.db.query(
            "SELECT f.id, f.size FROM library_files f WHERE MAX(f.created_at, COALESCE(f.last_printed_at, 0)) < ?"
            " AND NOT EXISTS (SELECT 1 FROM queue_items i WHERE i.file_id = f.id AND (i.status = 'queued'"
            "   OR i.id IN (SELECT item_id FROM queue_runs WHERE ended_at IS NULL)))"
            " AND NOT EXISTS (SELECT 1 FROM business_products b WHERE b.file_id = f.id AND b.archived = 0)",
            (cutoff,))

    def _old_queue(self, cutoff: float) -> list[int]:
        return [r["id"] for r in self.db.query(
            "SELECT id FROM queue_items WHERE status IN ('done', 'cancelled') AND finished_at IS NOT NULL"
            " AND finished_at < ? AND id NOT IN (SELECT item_id FROM queue_runs WHERE ended_at IS NULL)", (cutoff,))]

    def plan(self, now: float | None = None, settings: dict | None = None) -> dict:
        """What a clean-up would delete now (with the given or the saved settings)."""
        now = now or time.time()
        s = settings or self.settings()
        out = {"prints": 0, "files": 0, "file_bytes": 0, "queue_jobs": 0, "notifications": 0}
        if c := self._cut(s["history_days"], now):
            out["prints"] = len(self._old_jobs(c))
        if c := self._cut(s["files_days"], now):
            files = self._old_files(c)
            out["files"], out["file_bytes"] = len(files), sum(f["size"] or 0 for f in files)
        if c := self._cut(s["queue_days"], now):
            out["queue_jobs"] = len(self._old_queue(c))
        if c := self._cut(s["notify_days"], now):
            out["notifications"] = self.db.one("SELECT COUNT(*) AS n FROM notify_log WHERE at < ?", (c,))["n"]
        return out

    # ---------------------------------------------------------------- clean-up
    def run(self, now: float | None = None) -> dict:
        now = now or time.time()
        s = self.settings()
        out = {"prints": 0, "files": 0, "file_bytes": 0, "queue_jobs": 0, "notifications": 0, "at": now}
        if c := self._cut(s["history_days"], now):
            per_printer: dict[int, dict] = {}
            for j in self._old_jobs(c):
                agg = per_printer.setdefault(j["printer_id"], {"seconds": 0.0, "jobs": 0, "ids": []})
                if j["outcome"] != "cancelled":
                    agg["seconds"] += max(0.0, j["ended_at"] - j["started_at"])
                    agg["jobs"] += 1
                agg["ids"].append(j["id"])
            for pid, agg in per_printer.items():
                ids = agg.pop("ids")
                for i in range(0, len(ids), 500):
                    chunk = ids[i:i + 500]
                    self.db.execute(f"DELETE FROM print_jobs WHERE id IN ({','.join('?' * len(chunk))})", chunk)
                out["prints"] += len(ids)
                self.manager.events.emit("history_pruned", pid, agg)
        lib = getattr(self.app.state, "library", None)
        if (c := self._cut(s["files_days"], now)) and lib is not None:
            for f in self._old_files(c):
                lib.delete(f["id"])
                out["files"] += 1
                out["file_bytes"] += f["size"] or 0
        if c := self._cut(s["queue_days"], now):
            ids = self._old_queue(c)
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                self.db.execute(f"DELETE FROM queue_items WHERE id IN ({','.join('?' * len(chunk))})", chunk)
            out["queue_jobs"] = len(ids)
        if c := self._cut(s["notify_days"], now):
            out["notifications"] = self.db.one("SELECT COUNT(*) AS n FROM notify_log WHERE at < ?", (c,))["n"]
            self.db.execute("DELETE FROM notify_log WHERE at < ?", (c,))
        self.db.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
        if out["files"] or out["queue_jobs"]:
            q = getattr(self.app.state, "queue", None)
            if q is not None:
                q.changed()
        self.prefs.update({"last_run": now, "last_result": out})
        if any(out[k] for k in ("prints", "files", "queue_jobs", "notifications")):
            log.info("clean-up: %s", out)
        return out

    def usage(self) -> dict:
        db_bytes = sum((self.data_dir / f"printfarm.db{x}").stat().st_size
                       for x in ("", "-wal") if (self.data_dir / f"printfarm.db{x}").is_file())
        counts = {
            "prints": self.db.one("SELECT COUNT(*) AS n FROM print_jobs")["n"],
            "oldest_print": self.db.one("SELECT MIN(started_at) AS t FROM print_jobs")["t"],
            "files": self.db.one("SELECT COUNT(*) AS n FROM library_files")["n"],
            "notifications": self.db.one("SELECT COUNT(*) AS n FROM notify_log")["n"],
        }
        return {
            "database_bytes": db_bytes,
            "files_bytes": folder_size(self.data_dir / "library"),
            "backups_bytes": folder_size(self.data_dir / "backups"),
            "pictures_bytes": folder_size(self.data_dir / "printer_pictures"),
            **counts,
        }

    # ---------------------------------------------------------------- daily loop
    async def start(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def _loop(self):
        await asyncio.sleep(120)
        while True:
            try:
                if time.time() - (self.prefs.get("last_run") or 0) > DAY - 600:
                    await asyncio.to_thread(self.run)
            except Exception:  # noqa: BLE001
                log.exception("clean-up failed")
            await asyncio.sleep(3600)
