"""Printer firmware: what each printer runs, whether there is something newer, and updating it safely.

How an update reaches a printer depends on the brand (``PrinterAdapter.firmware_method``):

- ``printfarm``: Spoolmill installs it through the printer's API (Klipper/Moonraker's update manager,
  OctoPrint's Software Update). The printer downloads the update itself, so it needs internet.
- ``storage``: Spoolmill copies the update file onto the printer's SD card / USB stick (Bambu in LAN mode,
  Prusa); the owner then starts it on the printer's screen. Spoolmill's own computer downloads what it can.
- ``screen``: only on the printer's screen (Elegoo, Creality, Anycubic); the printer needs internet.

Safety: never while a printer prints (checked again right before), a start guard keeps the queue away during
an update, and nothing is installed without the owner pressing the button.

Printers behind Spoolmill's own printer network (``app.state.printernet``, Raspberry Pi Wi-Fi) have no internet
by default; ``open_internet(minutes)`` lets them out for a while and closes it again by itself, also after a restart.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Callable

import httpx

from ..i18n import tr
from ..models import ACTIVE_STATUSES, AdapterError, Status
from ..prefs import Prefs
from ..settings import is_enabled
from . import sources

log = logging.getLogger(__name__)

DEFAULTS = {
    "auto_check": True,        # look for new firmware by itself once a day
    "latest": {},              # source key -> {"version", "date", ..., "at", "error"}
    "notified": {},            # "pid:component" -> version we already told the owner about
    "log": [],                 # last updates: {at, printer_id, name, what, from, to, ok, message}
    "internet_until": 0,       # printer network: internet is on until (set by us)
    "internet_opened": False,  # we turned it on (so we turn it off again)
    "dismissed": {},           # pid -> version the owner chose to skip
}
LATEST_TTL_S = 12 * 3600
LATEST_RETRY_S = 3600
CHECK_EVERY_S = 24 * 3600
LOOP_S = 30 * 60
UPDATE_TIMEOUT_S = 45 * 60
POLL_S = 3.0
INTERNET_TICK_S = 60.0
GUARD_REASON = "Updating firmware"
MAX_FILE = 1024 * 1024 * 1024
FILE_EXT = (".zip", ".bin", ".bbf", ".img", ".swu", ".deb", ".tar", ".gz", ".hex")


class FirmwareError(Exception):
    """A problem the owner can do something about; the text is already in their language."""


def _host_ip(host: str) -> str:
    h = re.sub(r"^https?://", "", (host or "").strip()).split("/")[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def safe_name(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^\w.\-+() ]", "_", base)
    if not base or base.startswith("."):
        raise FirmwareError(tr("That file name can't be used"))
    if not base.lower().endswith(FILE_EXT):
        raise FirmwareError(tr("That doesn't look like a firmware file"))
    return base


class FirmwareService:
    def __init__(self, db, manager, data_dir: Path, state=None, fetch: Callable | None = None):
        self.db, self.manager, self.data_dir = db, manager, Path(data_dir)
        self.state = state                     # app.state (for printernet and notify), may be None in tests
        self.prefs = Prefs(db, "firmware", DEFAULTS)
        self.fetch = fetch or sources.fetch_latest
        self.info: dict[int, dict] = {}        # pid -> last check
        self.jobs: dict[int, dict] = {}        # pid -> running/last update
        self.copies: dict[int, dict] = {}      # pid -> running/last file copy
        self._loop: asyncio.Task | None = None
        self._internet_task: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()
        manager.add_start_guard(self._guard)
        manager.add_view_extra("firmware", self.view_extra)
        manager.events.subscribe(self._on_event)

    # ------------------------------------------------------------------ lifecycle
    def enabled(self) -> bool:
        return is_enabled(self.db, "firmware")

    async def start(self):
        self._loop = asyncio.create_task(self._run())
        if self.prefs.get("internet_opened"):
            self._schedule_internet_close()

    async def stop(self):
        for t in [self._loop, self._internet_task, *self._tasks]:
            if t:
                t.cancel()

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def _run(self):
        await asyncio.sleep(float(os.environ.get("SPOOLMILL_FIRMWARE_FIRST_CHECK_S", "90")))
        while True:
            try:
                if self.enabled() and self.prefs.get("auto_check"):
                    due = [pid for pid in self.manager.printers
                           if time.time() - (self.info.get(pid) or {}).get("checked_at", 0) > CHECK_EVERY_S]
                    if due:
                        await self.check_all(pids=due)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep checking tomorrow
                log.exception("firmware check failed")
            await asyncio.sleep(LOOP_S)

    def _on_event(self, event, pid, data):
        if event == "printer_removed":
            self.info.pop(pid, None)
            self.jobs.pop(pid, None)
            self.copies.pop(pid, None)
        elif event == "state_changed" and self.enabled() and self.prefs.get("auto_check"):
            # a printer that comes online for the first time today is checked soon after
            old, new = (data or {}).get("old"), (data or {}).get("new")
            if old == Status.OFFLINE.value and new != Status.OFFLINE.value and pid not in self.info \
                    and pid not in self.jobs:
                self._spawn(self._check_soon(pid))

    async def _check_soon(self, pid):
        await asyncio.sleep(20)
        try:
            await self.check(pid)
        except Exception:  # noqa: BLE001
            pass

    def _push(self, pid: int | None = None):
        if pid is not None:
            self.manager.touch(pid)
        self.manager.broadcast({"type": "firmware.update", "printer_id": pid})

    # ------------------------------------------------------------------ latest versions (from the makers)
    async def latest(self, kind: str, model: str, force: bool = False) -> dict | None:
        key = sources.source_key(kind, model)
        if not key:
            return None
        cache = dict(self.prefs.get("latest") or {})
        hit = cache.get(key)
        age = time.time() - (hit or {}).get("at", 0)
        fresh = hit and ((not hit.get("error") and age < LATEST_TTL_S) or (hit.get("error") and age < LATEST_RETRY_S))
        if hit and (fresh and not force or os.environ.get("SPOOLMILL_NO_FIRMWARE_DOWNLOADS")):
            return hit if hit.get("version") else None
        if os.environ.get("SPOOLMILL_NO_FIRMWARE_DOWNLOADS") and self.fetch is sources.fetch_latest:
            return None
        try:
            got = await self.fetch(kind, model)
            entry = {**(got or {}), "at": time.time(), "error": "" if got else "not_found"}
        except (httpx.HTTPError, ValueError, OSError) as e:
            log.info("firmware: could not look up %s: %s", key, e)
            entry = {**(hit or {}), "at": time.time(), "error": type(e).__name__}
        cache[key] = entry
        self.prefs.update({"latest": cache})
        return entry if entry.get("version") else None

    # ------------------------------------------------------------------ checking printers
    def _rt(self, pid: int):
        rt = self.manager.printers.get(pid)
        if not rt:
            raise FirmwareError(tr("The printer is turned off or doesn't exist"))
        return rt

    async def check(self, pid: int, force: bool = False) -> dict:
        rt = self._rt(pid)
        a = rt.adapter
        row = rt.row
        entry: dict = {"checked_at": time.time(), "components": [], "busy": False, "error": "", "latest": None}
        if rt.state.status == Status.OFFLINE:
            entry["error"] = "offline"
        else:
            if force:
                try:
                    await asyncio.wait_for(a.refresh_firmware(), 130)
                except (AdapterError, asyncio.TimeoutError):
                    pass  # e.g. Klipper refuses while printing; the last known status is fine
            try:
                fw = await asyncio.wait_for(a.firmware(), 70)
                if fw is None:
                    entry["error"] = "unsupported"
                else:
                    entry["components"] = [dict(c) for c in fw.get("components") or []]
                    entry["busy"] = bool(fw.get("busy"))
            except asyncio.TimeoutError:
                entry["error"] = "timeout"
            except AdapterError as e:
                entry["error"] = "printer"
                entry["message"] = str(e)
            except Exception as e:  # noqa: BLE001 - a broken answer must not stop the other printers
                log.exception("firmware check of printer %s failed", pid)
                entry["error"] = "printer"
                entry["message"] = type(e).__name__
        model = row.get("model") or ""
        if row["kind"] == "bambu" and not model:
            from ..adapters.bambu import model_from_serial
            model = model_from_serial(row["config"].get("serial", ""))
        try:
            latest = await self.latest(row["kind"], model, force=force)
        except Exception:  # noqa: BLE001
            latest = None
        if row["kind"] == "bambu":
            entry["links"] = sources.bambu_info(model)
        elif row["kind"] == "prusalink":
            entry["links"] = {"notes_url": (latest or {}).get("notes_url") or sources.PRUSA_PAGE,
                              "help_url": sources.PRUSA_HELP, "storage": "usb"}
        if latest:
            entry["latest"] = latest
            main = next((c for c in entry["components"] if c["id"] in ("ota", "firmware")), None)
            if main and not main.get("latest"):
                main["latest"] = latest["version"]
                main["update"] = sources.is_newer(latest["version"], main["version"])
        for c in entry["components"]:
            if c.get("update") is None and c.get("latest") and c.get("version"):
                c["update"] = sources.is_newer(c["latest"], c["version"])
        old = self.info.get(pid) or {}
        self.info[pid] = entry
        self._notify_new(pid, row["name"], entry)
        if old.get("components") != entry["components"] or old.get("busy") != entry["busy"] or old.get("error") != entry["error"]:
            self._push(pid)
        return entry

    async def check_all(self, force: bool = False, pids: list[int] | None = None) -> None:
        async with self._lock:
            sem = asyncio.Semaphore(4)

            async def one(pid):
                async with sem:
                    try:
                        await self.check(pid, force=force)
                    except FirmwareError:
                        pass
            await asyncio.gather(*(one(pid) for pid in (pids if pids is not None else list(self.manager.printers))))
        self._push()

    def _notify_new(self, pid: int, name: str, entry: dict):
        notified = dict(self.prefs.get("notified") or {})
        changed = False
        for c in entry["components"]:
            if not c.get("update") or not c.get("latest"):
                continue
            key = f"{pid}:{c['id']}"
            if notified.get(key) == c["latest"]:
                continue
            notified[key] = c["latest"]
            changed = True
            self.manager.events.emit("firmware_available", pid, {
                "name": name, "component": c["name"], "version": c.get("version", ""), "latest": c["latest"]})
        if changed:
            self.prefs.update({"notified": notified})

    # ------------------------------------------------------------------ what the UI shows
    def updates(self, pid: int) -> list[dict]:
        e = self.info.get(pid) or {}
        dismissed = (self.prefs.get("dismissed") or {}).get(str(pid))
        return [c for c in e.get("components") or [] if c.get("update")
                and not (dismissed and c.get("latest") == dismissed and c["id"] in ("ota", "firmware"))]

    def view_extra(self, pid: int) -> dict | None:
        """Small live summary in every printer view: card line, dashboard and the printer window."""
        if not self.enabled():
            return None
        e = self.info.get(pid)
        job = self.jobs.get(pid)
        copy = self.copies.get(pid)
        if not e and not job:
            return None
        ups = self.updates(pid)
        main = next((c for c in (e or {}).get("components") or [] if c["id"] in ("ota", "firmware")), None) \
            or next(iter((e or {}).get("components") or []), None)
        return {"updates": len(ups), "names": [c["name"] for c in ups][:4],
                "latest": next((c.get("latest") for c in ups if c.get("latest")), None),
                "version": (main or {}).get("version") or "", "main": (main or {}).get("name") or "",
                "updating": bool(job and job["state"] == "running"),
                "copying": bool(copy and copy["state"] == "running")}

    def _guard(self, pid: int) -> str | None:
        job = self.jobs.get(pid)
        return GUARD_REASON if job and job["state"] == "running" else None

    def printer(self, pid: int) -> dict:
        rt = self._rt(pid)
        a = rt.adapter
        e = self.info.get(pid) or {}
        return {
            "printer_id": pid, "name": rt.row["name"], "kind": rt.row["kind"], "model": rt.row.get("model") or "",
            "status": rt.state.status.value,
            "printing": rt.state.status in ACTIVE_STATUSES,
            "method": a.firmware_method, "checks_online": a.firmware_checks_online,
            "checked_at": e.get("checked_at"), "error": e.get("error", "") if e else "never",
            "message": e.get("message", ""),
            "busy": e.get("busy", False), "components": e.get("components") or [],
            "updates": len(self.updates(pid)), "latest": e.get("latest"), "links": e.get("links") or {},
            "dismissed": (self.prefs.get("dismissed") or {}).get(str(pid)),
            "job": self.jobs.get(pid), "copy": self.copies.get(pid),
            "internet": self.internet_for(rt),
        }

    def overview(self) -> dict:
        printers = []
        for pid in sorted(self.manager.printers, key=lambda p: self.manager.printers[p].row["name"].lower()):
            try:
                printers.append(self.printer(pid))
            except FirmwareError:
                continue
        return {"printers": printers, "summary": self.summary(), "auto_check": bool(self.prefs.get("auto_check")),
                "internet": self.internet(), "log": (self.prefs.get("log") or [])[-20:][::-1]}

    def summary(self) -> dict:
        items = []
        for pid, rt in self.manager.printers.items():
            for c in self.updates(pid):
                items.append({"printer_id": pid, "name": rt.row["name"], "component": c["name"],
                              "version": c.get("version", ""), "latest": c.get("latest") or "", "href": "#/firmware"})
        return {"updates": len({i["printer_id"] for i in items}), "items": items}

    def dismiss(self, pid: int, version: str | None):
        d = dict(self.prefs.get("dismissed") or {})
        if version:
            d[str(pid)] = version
        else:
            d.pop(str(pid), None)
        self.prefs.update({"dismissed": d})
        self._push(pid)

    # ------------------------------------------------------------------ installing (method "printfarm")
    def _ready_for_update(self, rt):
        st = rt.state.status
        if st in ACTIVE_STATUSES:
            raise FirmwareError(tr("{name} is printing. Update when the print is done.", name=rt.row["name"]))
        if st == Status.OFFLINE:
            raise FirmwareError(tr("{name} is offline", name=rt.row["name"]))

    async def update(self, pid: int, ids: list[str] | None = None) -> dict:
        rt = self._rt(pid)
        if rt.adapter.firmware_method != "printfarm":
            raise FirmwareError(tr("This printer is updated on its own screen, not from Spoolmill"))
        job = self.jobs.get(pid)
        if job and job["state"] == "running":
            raise FirmwareError(tr("An update is already running on this printer"))
        self._ready_for_update(rt)
        net = self.internet_for(rt)
        if net and not net["on"]:
            raise FirmwareError(tr("The printer can't reach the internet. Let printers on the printer network reach the internet first."))
        e = await self.check(pid)
        if e.get("busy"):
            raise FirmwareError(tr("The printer is already updating something. Try again in a few minutes."))
        can = {c["id"]: c for c in e["components"] if c.get("can_install")}
        want = [i for i in (ids or list(can)) if i in can]
        if not want:
            raise FirmwareError(tr("There is nothing to update"))
        self._ready_for_update(rt)  # once more, right before
        job = {"state": "running", "ids": want, "names": [can[i]["name"] for i in want], "started_at": time.time(),
               "from": {i: can[i].get("version", "") for i in want}, "to": {i: can[i].get("latest") or "" for i in want},
               "message": ""}
        self.jobs[pid] = job
        self._push(pid)
        self._spawn(self._run_update(pid, rt, job))
        return job

    async def _run_update(self, pid: int, rt, job: dict):
        ok, message = False, ""
        try:
            try:
                await rt.adapter.update_firmware(job["ids"])
            except AdapterError as e:
                if "404" in str(e) or "403" in str(e) or "401" in str(e):
                    raise
                message = str(e)  # the printer may restart in the middle of answering; wait and see
            deadline = time.time() + UPDATE_TIMEOUT_S
            settled = 0
            while time.time() < deadline:
                await asyncio.sleep(POLL_S)
                rt = self.manager.printers.get(pid) or rt
                try:
                    fw = await asyncio.wait_for(rt.adapter.firmware(), 30)
                except (AdapterError, asyncio.TimeoutError, httpx.HTTPError, OSError):
                    continue  # restarting
                if fw is None:
                    break
                if fw.get("busy"):
                    settled = 0
                    continue
                left = [c for c in fw.get("components") or [] if c["id"] in job["ids"] and c.get("update")]
                if not left:
                    ok, message = True, ""
                    break
                settled += 1
                if settled >= 3:
                    message = message or tr("The printer finished, but still reports an older version")
                    break
            else:
                message = tr("The update took too long. Check the printer.")
        except AdapterError as e:
            message = str(e)
        except asyncio.CancelledError:
            job.update(state="failed", message=tr("Spoolmill stopped during the update. Check the printer."))
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("firmware update failed")
            message = type(e).__name__
        job.update(state="done" if ok else "failed", message=message, ended_at=time.time())
        self._log(pid, rt.row["name"], ", ".join(job["names"]), job, ok, message)
        self.manager.events.emit("firmware_updated", pid, {"name": rt.row["name"], "ok": ok, "what": ", ".join(job["names"]),
                                                          "message": message})
        try:
            await self.check(pid)
        except Exception:  # noqa: BLE001
            pass
        self._push(pid)

    def _log(self, pid, name, what, job, ok, message):
        entries = list(self.prefs.get("log") or [])
        entries.append({"at": time.time(), "printer_id": pid, "name": name, "what": what,
                        "from": ", ".join(v for v in job.get("from", {}).values() if v),
                        "to": ", ".join(v for v in job.get("to", {}).values() if v), "ok": ok, "message": message})
        self.prefs.update({"log": entries[-50:]})

    # ------------------------------------------------------------------ update files (method "storage")
    async def put_file(self, pid: int, src: Path, filename: str) -> dict:
        rt = self._rt(pid)
        if rt.adapter.firmware_method != "storage":
            raise FirmwareError(tr("This printer can't receive update files from Spoolmill"))
        name = safe_name(filename)
        if rt.row["kind"] == "prusalink" and not name.lower().endswith(".bbf"):
            raise FirmwareError(tr("Prusa printers need the .bbf file"))
        self._ready_for_update(rt)
        copy = self.copies.get(pid)
        if copy and copy["state"] == "running":
            raise FirmwareError(tr("A file is already being copied to this printer"))
        copy = {"state": "running", "file": name, "started_at": time.time(), "message": "", "where": ""}
        self.copies[pid] = copy
        self._push(pid)
        try:
            where = await rt.adapter.put_firmware_file(src, name)
            copy.update(state="done", where=where or "", ended_at=time.time())
            self._log(pid, rt.row["name"], tr("Update file copied: {file}", file=name), {}, True, "")
        except AdapterError as e:
            copy.update(state="failed", message=str(e), ended_at=time.time())
        self._push(pid)
        if copy["state"] == "failed":
            raise FirmwareError(copy["message"])
        return copy

    async def fetch_and_put(self, pid: int) -> dict:
        """Download the maker's update file (Prusa) and copy it onto the printer."""
        rt = self._rt(pid)
        e = self.info.get(pid) or await self.check(pid)
        latest = e.get("latest") or {}
        url, name = latest.get("file_url"), latest.get("file_name")
        if not url or not name:
            raise FirmwareError(tr("Spoolmill can't download this update by itself. Download it from the maker and choose the file."))
        self._ready_for_update(rt)
        tmp = self.data_dir / "tmp-firmware"
        tmp.mkdir(parents=True, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=tmp, suffix=".part")
        os.close(fd)
        try:
            try:
                async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers=sources.HEADERS) as c:
                    async with c.stream("GET", url) as r:
                        r.raise_for_status()
                        size = 0
                        with open(path, "wb") as fh:
                            async for chunk in r.aiter_bytes(1 << 16):
                                size += len(chunk)
                                if size > MAX_FILE:
                                    raise FirmwareError(tr("The file is too big"))
                                fh.write(chunk)
            except httpx.HTTPError as ex:
                raise FirmwareError(tr("Couldn't download the update: {e}", e=type(ex).__name__)) from ex
            return await self.put_file(pid, Path(path), name)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    # ------------------------------------------------------------------ printer network: internet for a while
    def _printernet(self):
        pn = getattr(self.state, "printernet", None) if self.state is not None else None
        return pn if pn is not None and hasattr(pn, "set_internet") else None

    def internet(self) -> dict | None:
        """The printer network's internet switch, when Spoolmill runs one; else None."""
        pn = self._printernet()
        if not pn:
            return None
        try:
            subnet = pn.subnet()
        except Exception:  # noqa: BLE001
            return None
        if not subnet:
            return None
        on = bool(pn.prefs.get("internet"))
        until = self.prefs.get("internet_until") if self.prefs.get("internet_opened") and on else 0
        return {"subnet": subnet, "on": on, "until": until or None}

    def internet_for(self, rt) -> dict | None:
        """The printer network's internet switch if this printer sits behind it."""
        net = self.internet()
        if not net:
            return None
        try:
            if ipaddress.ip_address(_host_ip(rt.row["config"].get("host", ""))) not in ipaddress.ip_network(net["subnet"]):
                return None
        except ValueError:
            return None
        return net

    async def open_internet(self, minutes: int) -> dict:
        pn = self._printernet()
        if not pn or not self.internet():
            raise FirmwareError(tr("Spoolmill's printer network isn't on"))
        minutes = max(5, min(int(minutes), 240))
        was_on = bool(pn.prefs.get("internet"))
        if was_on and not self.prefs.get("internet_opened"):
            return self.internet()  # the owner keeps it on all the time; leave it alone
        await pn.set_internet(True)
        self.prefs.update({"internet_opened": True, "internet_until": time.time() + minutes * 60})
        self._schedule_internet_close()
        self._push()
        return self.internet()

    async def close_internet(self):
        pn = self._printernet()
        opened = self.prefs.get("internet_opened")
        self.prefs.update({"internet_opened": False, "internet_until": 0})
        if pn and opened:
            try:
                await pn.set_internet(False)
            except Exception:  # noqa: BLE001
                log.exception("could not turn printer internet off again")
        self._push()

    def _schedule_internet_close(self):
        if self._internet_task and not self._internet_task.done():
            self._internet_task.cancel()

        async def later():
            # wait while an update is still running, then close
            while True:
                left = float(self.prefs.get("internet_until") or 0) - time.time()
                if left > 0:
                    await asyncio.sleep(min(left, INTERNET_TICK_S))
                    continue
                if any(j["state"] == "running" for j in self.jobs.values()):
                    await asyncio.sleep(INTERNET_TICK_S / 2)
                    continue
                break
            await self.close_internet()
        self._internet_task = asyncio.create_task(later())
