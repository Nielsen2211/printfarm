"""Automatic plate changers: the queue keeps printing without anyone clearing plates.

Supported, per printer:

* **Swap code in the print file** (``method = "in_file"``): SwapMod, Chitu PlateCycler, 3D-Printomat, AutoFarm3D and
  push-off end G-code. The changer's G-code is in the slicer's end G-code, so when the printer reports "finished"
  the old plate is already out and a fresh one is on. PrintFarm marks the plate as cleared after ``wait_s``.
* **PrintFarm sends a command** (``method = "command"``): a Klipper macro (e.g. ``SWAP_PLATE``) or G-code that runs
  the changer, sent after a successful print. Moonraker answers when the macro is done; then we wait ``wait_s``.

Safety rules:

* Only after a **successful** print. A failed print keeps "Clear the plate" so a person looks first.
* The changer holds ``capacity`` empty plates (0 = no limit: the part is pushed off and the plate reused).
  Every swap uses one. With none left the printer takes no new print (start guard), and you get a notification.
  "Refilled" in the UI sets the count back.
* If sending the swap command fails, the plate stays "to be cleared" and you get an urgent notification.

Events on ``manager.events``: ``plate_swapped`` {plates_left}, ``plates_empty`` {}, ``plate_swap_failed`` {error}.
The planner reads ``printer_view["plate_swap"]`` to plan night runs without waiting for a person.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from ..db import Database
from ..i18n import tr
from ..settings import is_enabled

log = logging.getLogger(__name__)

# device key -> label, default method, default capacity, default command, help (English; Danish in da.py / JS)
DEVICES: dict[str, dict] = {
    "swapmod": {"label": "SwapMod", "method": "in_file", "capacity": 3, "wait_s": 30,
                "printers": "Bambu Lab A1 mini / A1"},
    "platecycler": {"label": "Chitu PlateCycler", "method": "in_file", "capacity": 5, "wait_s": 30,
                    "printers": "Bambu Lab A1 mini / A1"},
    "printomat": {"label": "3D-Printomat", "method": "in_file", "capacity": 4, "wait_s": 30,
                  "printers": "Bambu Lab A1"},
    "autofarm3d": {"label": "AutoFarm3D", "method": "in_file", "capacity": 0, "wait_s": 30,
                   "printers": "Bambu Lab, Prusa, Klipper"},
    "pushoff": {"label": "Push-off end G-code", "method": "in_file", "capacity": 0, "wait_s": 30,
                "printers": "Any printer"},
    "klipper_macro": {"label": "Klipper macro", "method": "command", "capacity": 0, "wait_s": 15, "command": "SWAP_PLATE",
                      "printers": "Klipper (Moonraker)"},
    "other": {"label": "Other plate changer", "method": "in_file", "capacity": 0, "wait_s": 30, "printers": ""},
}
METHODS = ("in_file", "command")
RECOVER_EVERY_S = 60.0


class PlateSwapService:
    def __init__(self, db: Database, manager):
        self.db = db
        self.manager = manager
        self._busy: set[int] = set()
        self._tasks: set[asyncio.Task] = set()
        manager.events.subscribe(self.on_event)
        manager.add_start_guard(self.guard)
        manager.add_view_extra("plate_swap", self.view_extra)

    @property
    def on(self) -> bool:
        return is_enabled(self.db, "plateswap")

    async def start(self):
        self._loop_task = asyncio.create_task(self._loop())

    async def stop(self):
        if getattr(self, "_loop_task", None):
            self._loop_task.cancel()

    async def _loop(self):
        while True:
            await asyncio.sleep(RECOVER_EVERY_S)
            try:
                await self.recover()
            except Exception:  # noqa: BLE001
                log.exception("plate swap recovery failed")

    async def recover(self) -> list[int]:
        """Pick up swaps that were missed, e.g. PrintFarm restarted during the night. Only for changers whose swap
        code is in the print file: there the swap already happened, we only have to free the printer."""
        if not self.on:
            return []
        done = []
        for r in self.db.query("SELECT * FROM plateswap_printers WHERE enabled = 1 AND method = 'in_file'"):
            pid = r["printer_id"]
            rt = self.manager.printers.get(pid)
            if pid in self._busy or not rt or not rt.row["plate_clear_pending"] or rt.state.status.value != "finished":
                continue
            job = self.db.one("SELECT * FROM print_jobs WHERE printer_id = ? ORDER BY started_at DESC LIMIT 1", (pid,))
            if not job or job["outcome"] != "success" or not job["ended_at"]:
                continue
            if r["last_swap_at"] and r["last_swap_at"] >= job["ended_at"]:
                continue
            if time.time() - job["ended_at"] < r["wait_s"] + RECOVER_EVERY_S:
                continue  # the normal swap is probably still running
            await self.swap(pid, job["name"] or "")
            done.append(pid)
        return done

    def changed(self, pid: int):
        self.manager.touch(pid)
        self.manager.broadcast({"type": "plateswap.update", "printer_id": pid})

    def note(self, pid: int, kind: str, **data):
        self.db.execute("INSERT INTO plateswap_log (printer_id, at, kind, data) VALUES (?,?,?,?)",
                        (pid, time.time(), kind, json.dumps(data)))
        self.db.execute("DELETE FROM plateswap_log WHERE id <= (SELECT MAX(id) - 1000 FROM plateswap_log)")

    # ---------------------------------------------------------------- config
    def get(self, pid: int) -> dict | None:
        return self.db.one("SELECT * FROM plateswap_printers WHERE printer_id = ?", (pid,))

    def view(self, pid: int) -> dict | None:
        r = self.get(pid)
        if not r:
            return None
        dev = DEVICES.get(r["device"], DEVICES["other"])
        return {"printer_id": pid, "enabled": bool(r["enabled"]), "device": r["device"], "device_label": dev["label"],
                "method": r["method"], "command": r["command"], "capacity": r["capacity"],
                "plates_left": r["plates_left"] if r["capacity"] else None, "wait_s": r["wait_s"],
                "swaps_total": r["swaps_total"], "last_swap_at": r["last_swap_at"], "last_error": r["last_error"],
                "swapping": pid in self._busy}

    def configure(self, pid: int, device: str, method: str | None = None, command: str = "", capacity: int | None = None,
                  wait_s: int | None = None, enabled: bool = True, plates_left: int | None = None) -> dict:
        p = self.db.get_printer(pid)
        if not p:
            raise LookupError(tr("Printer not found"))
        if device not in DEVICES:
            raise ValueError(tr("Unknown plate changer"))
        dev = DEVICES[device]
        method = method or dev["method"]
        if method not in METHODS:
            raise ValueError(tr("Unknown method"))
        command = (command or dev.get("command") or "").strip()
        if method == "command":
            if not command:
                raise ValueError(tr("Type the G-code or macro that runs the plate changer"))
            rt = self.manager.printers.get(pid)
            caps = rt.adapter.capabilities if rt else set()
            if rt and "gcode" not in caps:
                raise ValueError(tr("This printer can not receive G-code from PrintFarm. Put the swap code in the slicer's end G-code instead."))
        capacity = dev["capacity"] if capacity is None else max(0, min(int(capacity), 500))
        wait_s = dev["wait_s"] if wait_s is None else max(0, min(int(wait_s), 3600))
        old = self.get(pid)
        if plates_left is None:
            plates_left = capacity if not old or old["capacity"] != capacity else min(old["plates_left"], capacity)
        plates_left = max(0, min(int(plates_left), capacity)) if capacity else 0
        self.db.execute(
            "INSERT INTO plateswap_printers (printer_id, enabled, device, method, command, capacity, plates_left, wait_s,"
            " created_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(printer_id) DO UPDATE SET enabled=excluded.enabled,"
            " device=excluded.device, method=excluded.method, command=excluded.command, capacity=excluded.capacity,"
            " plates_left=excluded.plates_left, wait_s=excluded.wait_s, last_error=NULL",
            (pid, int(enabled), device, method, command if method == "command" else "", capacity, plates_left, wait_s,
             time.time()))
        self.changed(pid)
        return self.view(pid)

    def remove(self, pid: int):
        self.db.execute("DELETE FROM plateswap_printers WHERE printer_id = ?", (pid,))
        self.changed(pid)

    def refill(self, pid: int, plates: int | None = None) -> dict:
        r = self.get(pid)
        if not r:
            raise LookupError(tr("This printer has no plate changer"))
        n = r["capacity"] if plates is None else max(0, min(int(plates), max(r["capacity"], 0)))
        self.db.execute("UPDATE plateswap_printers SET plates_left = ?, last_error = NULL WHERE printer_id = ?", (n, pid))
        self.note(pid, "refill", plates=n)
        self.changed(pid)
        return self.view(pid)

    def log(self, pid: int | None = None, limit: int = 50) -> list[dict]:
        where, params = ("WHERE l.printer_id = ?", [pid]) if pid else ("", [])
        rows = self.db.query(f"SELECT l.*, p.name AS printer_name FROM plateswap_log l JOIN printers p ON p.id = l.printer_id"
                             f" {where} ORDER BY l.id DESC LIMIT ?", (*params, limit))
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return rows

    def all(self) -> list[dict]:
        return [v for r in self.db.query("SELECT printer_id FROM plateswap_printers") if (v := self.view(r["printer_id"]))]

    # ---------------------------------------------------------------- farm hooks
    def view_extra(self, pid: int) -> dict | None:
        if not self.on:
            return None
        v = self.view(pid)
        if not v or not v["enabled"]:
            return None
        return {k: v[k] for k in ("device", "device_label", "method", "capacity", "plates_left", "wait_s", "swapping",
                                  "last_error", "swaps_total")}

    def guard(self, pid: int) -> str | None:
        if not self.on:
            return None
        r = self.get(pid)
        if not r or not r["enabled"]:
            return None
        if pid in self._busy:
            return "Swapping the plate"
        if r["capacity"] and r["plates_left"] <= 0:
            return "No empty plates left in the plate changer"
        return None

    def on_event(self, event: str, pid: int, data: dict):
        if event != "job_finished" or not self.on:
            return
        r = self.get(pid)
        if not r or not r["enabled"]:
            return
        if data.get("outcome") != "success":
            if data.get("outcome") == "failed":
                self.note(pid, "not_swapped", name=data.get("name") or "")
            return
        try:
            task = asyncio.get_running_loop().create_task(self.swap(pid, data.get("name") or ""))
        except RuntimeError:
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def swap(self, pid: int, job_name: str = ""):
        """Run the plate change after a successful print, then free the printer for the next job."""
        r = self.get(pid)
        if not r or pid in self._busy:
            return
        self._busy.add(pid)
        self.changed(pid)
        try:
            if r["method"] == "command":
                try:
                    await self.manager.send_gcode(pid, r["command"])
                except Exception as e:  # noqa: BLE001
                    err = str(e) or e.__class__.__name__
                    self.db.execute("UPDATE plateswap_printers SET last_error = ? WHERE printer_id = ?", (err, pid))
                    self.note(pid, "error", error=err, name=job_name)
                    self.manager.events.emit("plate_swap_failed", pid, {"error": err})
                    return
            if r["wait_s"]:
                await asyncio.sleep(r["wait_s"])
            rt = self.manager.printers.get(pid)
            if not rt or not rt.row["plate_clear_pending"]:
                return  # someone cleared it already, or the printer went away
            if rt.state.status.value not in ("finished", "idle"):
                return  # e.g. an error during the swap: leave it to a person
            left = max(0, r["plates_left"] - 1) if r["capacity"] else 0
            self.db.execute("UPDATE plateswap_printers SET plates_left = ?, swaps_total = swaps_total + 1,"
                            " last_swap_at = ?, last_error = NULL WHERE printer_id = ?", (left, time.time(), pid))
            self.note(pid, "swap", name=job_name, plates_left=left if r["capacity"] else None)
            self._busy.discard(pid)
            await self.manager.clear_plate(pid, auto=True)
            self.manager.events.emit("plate_swapped", pid, {"plates_left": left if r["capacity"] else None})
            if r["capacity"] and left == 0:
                self.note(pid, "empty")
                self.manager.events.emit("plates_empty", pid, {})
        except Exception:  # noqa: BLE001
            log.exception("plate swap failed on %s", pid)
        finally:
            self._busy.discard(pid)
            self.changed(pid)
