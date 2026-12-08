"""Keeps one live connection per printer, tracks farm-level state and tells the UI.

Other features (queue, filament, business) should hook in through ``events``:

    manager.events.subscribe(handler)   # handler(event: str, printer_id: int, data: dict)

Events: ``state_changed``, ``job_started``, ``job_finished`` (data: outcome, job_id),
``plate_cleared``, ``printer_added``, ``printer_removed``, ``print_sent`` (data: path, filename, options;
sent right after a file was handed to a printer, the file is deleted when handlers return).
Handlers run on the event loop; they may be plain functions or coroutines.

Feature modules can also take part in two farm decisions without editing this file:

    manager.add_start_guard(fn)   # fn(printer_id) -> str | None: a reason not to start new prints
                                  #   (e.g. "I vedligehold"); shown in the view as ``hold_reason``
    manager.add_view_extra(key, fn)  # fn(printer_id) -> dict | None, added to printer_view[key]
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from .adapters import ADAPTERS, PrinterAdapter
from .db import Database
from .models import ACTIVE_STATUSES, AdapterError, PrinterState, Status, job_elapsed
from .i18n import tr

log = logging.getLogger(__name__)

MASK = "••••••"

# Why a printer "needs you", most urgent first.
NEEDS_ORDER = ["error", "failed", "paused", "ask_finished", "clear_plate"]


class EventBus:
    def __init__(self):
        self._handlers: list[Callable] = []

    def subscribe(self, handler: Callable[[str, int, dict], Any]):
        self._handlers.append(handler)

    def emit(self, event: str, printer_id: int, data: dict | None = None):
        for h in list(self._handlers):
            try:
                res = h(event, printer_id, data or {})
                if inspect.isawaitable(res):
                    asyncio.ensure_future(res)
            except Exception:  # noqa: BLE001
                log.exception("event handler failed for %s", event)


class PrinterRuntime:
    def __init__(self, row: dict, adapter: PrinterAdapter):
        self.row = row
        self.adapter = adapter
        self.state = PrinterState()
        self.open_job_id: int | None = None
        self.job_started_at: float | None = None  # started_at of the open job, to correct it without a database read
        # The open job was out of sight (printer offline or Spoolmill restarted) since we last saw it print.
        self.unseen_since: float | None = None
        # The printer came back idle after an unseen job: we can't tell if it finished, so we ask.
        self.ask_finished = False


def needs_attention(status: Status, plate_clear_pending: bool, ask_finished: bool = False) -> str | None:
    if status == Status.ERROR:
        return "error"
    if status == Status.FAILED:
        return "failed" if plate_clear_pending else None
    if status == Status.PAUSED:
        return "paused"
    if ask_finished:
        return "ask_finished"
    if status in (Status.FINISHED, Status.IDLE) and plate_clear_pending:
        return "clear_plate"
    return None


class PrinterManager:
    def __init__(self, db: Database):
        self.db = db
        self.printers: dict[int, PrinterRuntime] = {}
        self.events = EventBus()
        self._listeners: set[asyncio.Queue] = set()
        self._dirty: set[int] = set()
        self._flush_task: asyncio.Task | None = None
        self._guards: list[Callable[[int], str | None]] = []
        self._extras: dict[str, Callable[[int], dict | None]] = {}

    # ---- extension points --------------------------------------------
    def add_start_guard(self, fn: Callable[[int], str | None]):
        """``fn(printer_id)`` returns a short Danish reason why no new print may start there, or None."""
        self._guards.append(fn)

    def add_view_extra(self, key: str, fn: Callable[[int], dict | None]):
        """Add ``fn(printer_id)`` to every printer view under ``key`` (live in the UI)."""
        self._extras[key] = fn

    def hold_reason(self, pid: int) -> str | None:
        for g in self._guards:
            try:
                why = g(pid)
            except Exception:  # noqa: BLE001
                log.exception("start guard failed")
                continue
            if why:
                return why
        return None

    def touch(self, pid: int):
        """Mark a printer as changed so its view is pushed to the browsers."""
        self._dirty.add(pid)

    # ---- lifecycle ---------------------------------------------------
    async def start(self):
        for row in self.db.list_printers():
            if row["enabled"]:
                await self._connect(row)
        self._flush_task = asyncio.create_task(self._flush_loop())

    async def stop(self):
        if self._flush_task:
            self._flush_task.cancel()
        for rt in list(self.printers.values()):
            await rt.adapter.stop()
        self.printers.clear()

    async def _connect(self, row: dict):
        cls = ADAPTERS.get(row["kind"])
        if not cls:
            log.error("unknown printer kind %s", row["kind"])
            return
        pid = row["id"]
        adapter = cls(row["config"], lambda st, pid=pid: self._on_state(pid, st))
        rt = PrinterRuntime(row, adapter)
        job = self.db.open_job(pid)
        rt.open_job_id = job["id"] if job else None
        rt.job_started_at = job["started_at"] if job else None
        if job:
            rt.unseen_since = time.time()  # we don't know what happened while Spoolmill was off
        self.printers[pid] = rt
        try:
            await adapter.start()
        except Exception as e:  # noqa: BLE001
            log.exception("could not start printer %s", pid)
            self._on_state(pid, PrinterState(status=Status.OFFLINE, error=str(e)))

    async def reload(self, pid: int):
        """Reconnect a printer after its settings changed (or it was added/removed)."""
        if pid in self.printers:
            await self.printers.pop(pid).adapter.stop()
        row = self.db.get_printer(pid)
        if row and row["enabled"]:
            await self._connect(row)
        self._dirty.add(pid)

    # ---- state tracking ----------------------------------------------
    def _on_state(self, pid: int, new: PrinterState):
        rt = self.printers.get(pid)
        if not rt:
            return
        old = rt.state
        rt.state = new
        row = rt.row
        was_active = old.status in ACTIVE_STATUSES
        is_active = new.status in ACTIVE_STATUSES

        if rt.open_job_id is not None and new.status == Status.OFFLINE and rt.unseen_since is None:
            rt.unseen_since = time.time()
        if is_active:
            rt.unseen_since = None
            rt.ask_finished = False  # it is still (or again) printing the same job

        if is_active and rt.open_job_id is None:
            # Spoolmill may first see a print long after it began (it was off, or the printer was just added):
            # count from the printer's own start, not from the moment we noticed it.
            ran = job_elapsed(new)
            rt.job_started_at = time.time() - (ran or 0)
            rt.open_job_id = self.db.start_job(pid, new.job_name, rt.job_started_at)
            self._set_pending(rt, False)
            self.events.emit("job_started", pid, {"job_id": rt.open_job_id, "name": new.job_name})
        elif rt.open_job_id is not None and new.status == Status.IDLE and (rt.unseen_since is not None or rt.ask_finished):
            # Idle after a gap: the print may have finished or been stopped while we couldn't see it.
            # Guessing "stopped" would print the copy again, so the person tells us (confirm_finished).
            rt.ask_finished = True
        elif rt.open_job_id is not None and new.status in (Status.FINISHED, Status.FAILED, Status.IDLE, Status.ERROR):
            rt.ask_finished = False
            rt.unseen_since = None
            outcome = {Status.FINISHED: "success", Status.FAILED: "failed",
                       Status.ERROR: "failed", Status.IDLE: "cancelled"}[new.status]
            ran = new.elapsed_s if new.elapsed_s else old.elapsed_s if was_active else None
            self.db.end_job(rt.open_job_id, outcome, ran)
            self.events.emit("job_finished", pid, {"job_id": rt.open_job_id, "outcome": outcome, "name": new.job_name})
            rt.open_job_id = rt.job_started_at = None
            if new.status in (Status.FINISHED, Status.FAILED):
                self._set_pending(rt, True)
        elif was_active and new.status in (Status.FINISHED, Status.FAILED):
            self._set_pending(rt, True)
        elif is_active and new.elapsed_s and rt.open_job_id is not None:
            # The printer tells how long the print has run: keep the start in step (a pause or a late first sighting).
            real_start = time.time() - new.elapsed_s
            if rt.job_started_at is None or abs(real_start - rt.job_started_at) > 120:
                rt.job_started_at = real_start
                self.db.set_job_start(rt.open_job_id, real_start)

        if new.status == Status.IDLE and row["plate_clear_pending"] and old.status in (Status.FINISHED, Status.FAILED):
            # Some printers return to idle on their own once the plate is removed and confirmed.
            self._set_pending(rt, False)

        if old.status != new.status:
            self.events.emit("state_changed", pid, {"old": old.status.value, "new": new.status.value})
        self._dirty.add(pid)

    def _set_pending(self, rt: PrinterRuntime, value: bool):
        if bool(rt.row["plate_clear_pending"]) != value:
            rt.row["plate_clear_pending"] = int(value)
            self.db.update_printer(rt.row["id"], plate_clear_pending=int(value))

    # ---- views -------------------------------------------------------
    def printer_view(self, pid: int) -> dict | None:
        row = self.db.get_printer(pid) if pid not in self.printers else self.printers[pid].row
        if row is None:
            return None
        rt = self.printers.get(pid)
        cls = ADAPTERS.get(row["kind"])
        state = rt.state if rt else PrinterState(status=Status.OFFLINE, error=tr("Turned off") if not row["enabled"] else None)
        pending = bool(row["plate_clear_pending"])
        display = state.status.value
        if state.status == Status.FINISHED and not pending:
            display = "ready"
        if state.status == Status.FAILED and not pending:
            display = "ready"
        secret = cls.secret_keys if cls else ()
        view = {
            "id": row["id"],
            "name": row["name"],
            "kind": row["kind"],
            "group": row["group_name"],
            "position": row["position"],
            "model": row["model"],
            "enabled": bool(row["enabled"]),
            "config": {k: (MASK if k in secret and v else v) for k, v in row["config"].items()},
            "plate_clear_pending": pending,
            "display_status": display,
            "needs": needs_attention(state.status, pending, bool(rt and rt.ask_finished)),
            "can_start": self.can_start(row["id"])[0],
            "hold_reason": self.hold_reason(row["id"]),
            "capabilities": sorted(cls.capabilities) if cls else [],
            "accepts": list(cls.accepts) if cls else [],
            "state": state.to_dict(),
        }
        for key, fn in self._extras.items():
            try:
                view[key] = fn(row["id"])
            except Exception:  # noqa: BLE001
                log.exception("view extra %s failed", key)
                view[key] = None
        return view

    def all_views(self) -> list[dict]:
        return [v for r in self.db.list_printers() if (v := self.printer_view(r["id"]))]

    # ---- live updates to browsers ------------------------------------
    def listen(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._listeners.add(q)
        return q

    def unlisten(self, q: asyncio.Queue):
        self._listeners.discard(q)

    def broadcast(self, msg: dict):
        for q in list(self._listeners):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                pass  # slow client; it will get the next snapshot

    async def _flush_loop(self):
        while True:
            await asyncio.sleep(0.5)
            self.flush()

    def flush(self):
        if not self._dirty:
            return
        ids, self._dirty = self._dirty, set()
        views, removed = [], []
        for pid in ids:
            v = self.printer_view(pid)
            (views.append(v) if v else removed.append(pid))
        self.broadcast({"type": "update", "printers": views, "removed": removed})

    # ---- commands ----------------------------------------------------
    def _rt(self, pid: int) -> PrinterRuntime:
        rt = self.printers.get(pid)
        if not rt:
            raise AdapterError(tr("The printer is turned off or doesn't exist"))
        return rt

    async def command(self, pid: int, action: str):
        rt = self._rt(pid)
        if action not in rt.adapter.capabilities:
            raise AdapterError(tr("This printer doesn't support that action"))
        await getattr(rt.adapter, action)()

    async def clear_plate(self, pid: int, auto: bool = False):
        """The plate is empty again. ``auto``: cleared by a plate changer, not by a person."""
        rt = self._rt(pid)
        if rt.state.status in ACTIVE_STATUSES:
            raise AdapterError(tr("The printer is busy printing"))
        self._set_pending(rt, False)
        if rt.state.status == Status.FAILED:
            rt.state = replace(rt.state, error=None)
        self.events.emit("plate_cleared", pid, {"auto": auto})
        self._dirty.add(pid)

    def confirm_finished(self, pid: int, finished: bool):
        """Answer for a print that ended while the printer was out of sight (needs ``ask_finished``)."""
        rt = self._rt(pid)
        if not rt.ask_finished or rt.open_job_id is None:
            raise AdapterError(tr("There is no print to confirm"))
        outcome = "success" if finished else "cancelled"
        job_id = rt.open_job_id
        job = self.db.one("SELECT name FROM print_jobs WHERE id = ?", (job_id,))
        # It ended at the latest when we lost sight of it; that is closer than now for the history.
        self.db.end_job(job_id, outcome, at=rt.unseen_since)
        rt.open_job_id, rt.job_started_at, rt.unseen_since, rt.ask_finished = None, None, None, False
        if finished:
            self._set_pending(rt, True)  # the print is probably still on the plate
        self.events.emit("job_finished", pid, {"job_id": job_id, "outcome": outcome, "name": job["name"] if job else None})
        self._dirty.add(pid)

    def can_start(self, pid: int) -> tuple[bool, str | None]:
        """Whether a new print may be started now (used by the UI and, later, the queue)."""
        rt = self.printers.get(pid)
        if not rt:
            return False, tr("The printer is turned off")
        st = rt.state.status
        if st in (Status.OFFLINE, Status.ERROR):
            return False, tr("The printer isn't ready")
        if st in ACTIVE_STATUSES:
            return False, tr("The printer is busy")
        if rt.ask_finished:
            return False, tr("Tell Spoolmill if the last print finished")
        if rt.row["plate_clear_pending"]:
            return False, tr("Clear the plate first")
        why = self.hold_reason(pid)
        if why:
            return False, tr(why)  # guards give fixed English texts; tr() shows them in the user's language
        return True, None

    async def send_gcode(self, pid: int, script: str):
        rt = self._rt(pid)
        if "gcode" not in rt.adapter.capabilities:
            raise AdapterError(tr("This printer can not receive G-code from Spoolmill"))
        await rt.adapter.send_gcode(script)

    async def test_connection(self, kind: str, config: dict, timeout: float = 10.0) -> dict:
        """Connect once with the given settings and report what we got (used by the setup wizard)."""
        cls = ADAPTERS.get(kind)
        if not cls:
            raise AdapterError(tr("Unknown printer type: {kind}", kind=kind))
        got: asyncio.Future = asyncio.get_running_loop().create_future()
        last: list[PrinterState] = []

        def on_update(st: PrinterState):
            last.append(st)
            if st.status != Status.OFFLINE and not got.done():
                got.set_result(st)

        adapter = cls(config, on_update)
        try:
            await adapter.start()
            try:
                st = await asyncio.wait_for(asyncio.shield(got), timeout)
                try:
                    info = await asyncio.wait_for(adapter.describe(), 4)
                except Exception:  # noqa: BLE001 - extra info is a bonus
                    info = {}
                return {"ok": True, "state": st.to_dict(), "info": info}
            except asyncio.TimeoutError:
                err = next((s.error for s in reversed(last) if s.error), None)
                return {"ok": False, "error": err or tr("The printer didn't answer")}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        finally:
            await adapter.stop()

    async def start_print(self, pid: int, path: Path, filename: str, options: dict | None = None):
        ok, why = self.can_start(pid)
        if not ok:
            raise AdapterError(why)
        rt = self._rt(pid)
        ext = Path(filename).suffix.lower()
        if ext not in rt.adapter.accepts:
            raise AdapterError(tr("The printer doesn't take {ext} files (only {accepts})", ext=ext, accepts=', '.join(rt.adapter.accepts)))
        await rt.adapter.start_print(path, filename, options or {})
        # The file still exists here: handlers that want to read it (filament use, print time) must do so now.
        self.events.emit("print_sent", pid, {"path": str(path), "filename": filename, "options": options or {}})
