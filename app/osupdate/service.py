"""System updates for the computer PrintFarm runs on: look for them once a day, install them with one click.

Never while a printer is printing (on a Raspberry Pi that also runs Klipper, an update could restart it mid-print),
and the restart afterwards is the owner's choice, also never while printing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import time
from pathlib import Path
from typing import Callable

from ..i18n import tr
from ..prefs import Prefs
from . import helper
from ..installcmd import install_command
from .helper import HelperError

log = logging.getLogger(__name__)

CHECK_EVERY_S = 24 * 3600
FIRST_CHECK_S = 120          # first look a little after start, so a fresh Pi shows its updates soon
POLL_S = 3                   # while installing
BUSY = {"printing", "paused", "preparing"}
INSTALL_CMD = install_command()
DEFAULTS = {"auto_check": True}
STATE_FILE = ".osupdate.json"   # last check result; starts with a dot, so backups skip it
EMPTY = {"last": None, "last_check_at": 0, "last_error": ""}

# Helper error codes -> what the owner reads (English source, Danish in da.py)
TEXTS = {
    "no_helper": "System updates need a small helper. Run this once on the PrintFarm computer (it asks for your password):",
    "no_sudo": "PrintFarm is not allowed to run the update helper. Run this once on the PrintFarm computer:",
    "no_manager": "This computer's system cannot be updated from PrintFarm (no apt or dnf).",
    "busy": "A system update is already running.",
    "refresh_failed": "The list of updates could not be downloaded. Check the internet connection and try again.",
    "check_failed": "Looking for system updates failed.",
    "install_failed": "Installing the system updates failed. PrintFarm tried to repair it; see the log.",
    "firmware_failed": "The bootloader firmware could not be updated. The other updates were installed.",
    "start_failed": "The update could not be started.",
    "reboot_failed": "The computer could not be restarted.",
    "interrupted": "The update was interrupted (the power went, or it was stopped). Try again: it continues where it stopped.",
    "timeout": "The helper did not answer in time.",
    "failed": "Something went wrong.",
}


def _platform_reason(system: str, install_kind: str) -> str | None:
    if system != "Linux":
        return "not_linux"
    if install_kind == "docker" or os.path.exists("/.dockerenv"):
        return "docker"
    return None


class OsUpdates:
    def __init__(self, db, manager, broadcast: Callable[[dict], None], data_dir: Path, *, system: str | None = None,
                 install_kind: str | None = None):
        self.db = db
        self.file = Path(data_dir) / STATE_FILE
        self.manager = manager
        self.broadcast = broadcast
        self.prefs = Prefs(db, "osupdate", DEFAULTS)
        self.system = system or platform.system()
        self.install_kind = install_kind if install_kind is not None else os.environ.get("PRINTFARM_INSTALL", "")
        self.status: dict | None = None      # helper "status"
        self.reason: str | None = None       # why it cannot work here (code)
        self.progress: dict | None = None    # helper "progress" while/after installing
        self.checking = False
        self.error = ""                      # last action's error (text)
        self._task: asyncio.Task | None = None
        self._poller: asyncio.Task | None = None

    # ---- saved state (a file, not settings: the package list can be long) ----------------------
    def saved(self) -> dict:
        try:
            return {**EMPTY, **json.loads(self.file.read_text())}
        except (OSError, ValueError):
            return dict(EMPTY)

    def save(self, **values):
        st = {**self.saved(), **values}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(self.file)

    # ---- helpers --------------------------------------------------------------------------------
    def text(self, code: str, detail: str = "") -> str:
        msg = tr(TEXTS.get(code, TEXTS["failed"]), cmd=INSTALL_CMD)
        return f"{msg} ({detail})" if detail and code in ("refresh_failed", "check_failed", "failed", "start_failed") else msg

    def busy_printers(self) -> list[str]:
        out = []
        for v in self.manager.all_views():
            if (v.get("state") or {}).get("status") in BUSY:
                out.append(v["name"])
        return out

    def push(self):
        self.broadcast({"type": "osupdate.update"})

    async def refresh_status(self) -> dict | None:
        self.reason = _platform_reason(self.system, self.install_kind)
        if self.reason:
            self.status = None
            return None
        try:
            self.status = await helper.call("status", timeout=20)
            self.reason = None if self.status.get("manager") else "no_manager"
        except HelperError as e:
            self.status, self.reason = None, e.code if e.code in ("no_helper", "no_sudo") else "no_helper"
        return self.status

    @property
    def supported(self) -> bool:
        return self.reason is None and self.status is not None

    # ---- life cycle -----------------------------------------------------------------------------
    async def boot(self):
        await self.refresh_status()
        if self.supported and self.status.get("running"):
            self._start_poller()
        if not os.environ.get("PRINTFARM_NO_OSUPDATE_LOOP"):
            self._task = asyncio.create_task(self._loop())

    async def close(self):
        for t in (self._task, self._poller):
            if t:
                t.cancel()

    async def _loop(self):
        await asyncio.sleep(FIRST_CHECK_S)
        while True:
            try:
                if self.reason in (None, "no_helper", "no_sudo"):
                    await self.refresh_status()
                p = {**self.prefs.all(), **self.saved()}
                if (self.supported and p["auto_check"] and not self.checking and not (self.progress or {}).get("running")
                        and time.time() - float(p["last_check_at"] or 0) > CHECK_EVERY_S):
                    await self.check(auto=True)
            except Exception:  # noqa: BLE001 - keep the loop alive
                log.exception("osupdate loop")
            await asyncio.sleep(600)

    # ---- actions --------------------------------------------------------------------------------
    async def check(self, auto: bool = False) -> dict:
        if not self.supported:
            await self.refresh_status()
        if not self.supported:
            raise HelperError(self.reason or "no_helper")
        self.checking = True
        self.push()
        try:
            res = await helper.call("check", timeout=900)
            self.save(last=res, last_check_at=time.time(), last_error="")
            self.error = ""
            if self.status is not None:
                self.status["reboot_required"] = bool(res.get("reboot_required"))
            return res
        except HelperError as e:
            msg = self.text(e.code, e.detail)
            self.save(last_check_at=time.time(), last_error=msg)
            if not auto:
                raise
            log.info("System update check failed: %s", msg)
            return {}
        finally:
            self.checking = False
            self.push()

    async def install(self, eeprom: bool) -> dict:
        if not self.supported:
            raise HelperError(self.reason or "no_helper")
        res = await helper.call("install", {"eeprom": bool(eeprom)}, timeout=60)
        self.progress = {"running": True, "step": "start", "log": [], "started_at": time.time()}
        self.error = ""
        self._start_poller()
        self.push()
        return res

    def _start_poller(self):
        if self._poller and not self._poller.done():
            return
        self._poller = asyncio.create_task(self._poll())

    async def _poll(self):
        while True:
            try:
                self.progress = await helper.call("progress", timeout=20)
            except HelperError as e:
                log.info("System update progress failed: %s", e.code)
            self.push()
            if not (self.progress or {}).get("running"):
                break
            await asyncio.sleep(POLL_S)
        p = self.progress or {}
        if p.get("ok"):
            last = self.saved()["last"] or {}
            eeprom = last.get("eeprom")
            if eeprom and p.get("eeprom"):
                eeprom = {**eeprom, "available": False}
            # What was offered is installed now; a fresh check runs at the next round of the loop.
            self.save(last={**last, "packages": [], "removed": [], "eeprom": eeprom,
                            "reboot_required": bool(p.get("reboot_required"))},
                      last_check_at=time.time() - CHECK_EVERY_S + 3600)
        if self.status is not None:
            self.status["reboot_required"] = bool(p.get("reboot_required"))
            self.status["running"] = False
        self.push()

    async def reboot(self) -> dict:
        if not self.supported:
            raise HelperError(self.reason or "no_helper")
        return await helper.call("reboot", timeout=40)

    # ---- what the browser gets --------------------------------------------------------------------
    def view(self) -> dict:
        p = {**self.prefs.all(), **self.saved()}
        last = p["last"] or None
        pkgs = (last or {}).get("packages") or []
        eeprom = (last or {}).get("eeprom")
        prog = self.progress or {}
        running = bool(prog.get("running")) or bool((self.status or {}).get("running") and not self.progress)
        reboot = bool((self.status or {}).get("reboot_required")) or bool(prog.get("reboot_required"))
        count = len(pkgs) + (1 if eeprom and eeprom.get("available") else 0)
        return {
            "supported": self.supported,
            "reason": self.reason,
            "reason_text": self.text(self.reason) if self.reason not in (None, "not_linux", "docker") else "",
            "install_cmd": INSTALL_CMD,
            "model": (self.status or {}).get("model") or "",
            "os": (self.status or {}).get("os") or "",
            "manager": (self.status or {}).get("manager"),
            "raspberry_pi": "raspberry pi" in ((self.status or {}).get("model") or "").lower(),
            "auto_check": bool(p["auto_check"]),
            "checking": self.checking,
            "checked_at": (last or {}).get("checked_at") or None,
            "check_error": p["last_error"] or "",
            "packages": pkgs[:200],
            "package_count": len(pkgs),
            "security_count": sum(1 for x in pkgs if x.get("security")),
            "removed": (last or {}).get("removed") or [],
            "eeprom": eeprom,
            "count": count if self.supported else 0,
            "running": running,
            "progress": {k: prog.get(k) for k in ("step", "log", "ok", "error", "started_at", "finished_at",
                                                    "changed_count", "eeprom")} if prog else None,
            "progress_error": self.text(prog["error"]) if prog.get("ok") is False and prog.get("error") else "",
            "reboot_required": reboot and self.supported,
            "busy": self.busy_printers(),
        }
