"""Backup, restore and update: /api/system/..."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..i18n import tr
from ..prefs import Prefs
from . import da  # noqa: F401 - registers the Danish texts
from .backup import NAME_RE, RESTORED_MARK, BackupError, BackupStore
from .. import __version__
from .updater import ONE_CLICK, RELEASES_URL, UpdateError, Updater

log = logging.getLogger(__name__)

DEFAULTS = {
    "auto": True,             # nightly backup
    "time": "03:30",          # local time for the nightly backup
    "keep": 14,               # automatic backups to keep
    "include_files": True,    # include the file library
    "copy_to": "",            # also copy each backup to this folder (USB stick, NAS)
    "check_updates": True,    # look for a new version every hour
    "auto_update": False,     # install a new version by itself at night (git and Windows installs)
    "last_auto_day": "",
    "last_error": "",
    "last_error_at": 0,
}
UPDATE_CHECK_S = 3600   # a new release shows within the hour (GitHub allows 60 unauthenticated calls an hour)
AUTO_UPDATE_HOURS = range(2, 5)   # "install by itself" runs between 02:00 and 05:00 local time


class CreateIn(BaseModel):
    include_files: bool | None = None
    kind: Literal["manual", "before-update"] = "manual"


def restart_process():
    """Replace this process with a fresh copy of itself (same PID, same arguments)."""
    log.info("Restarting Spoolmill")
    logging.shutdown()
    if os.name == "nt":
        # Windows has no real exec (os.execv also breaks paths with spaces such as "Program Files"): start a new
        # process that waits until this one has let go of the port, then leave.
        import subprocess
        subprocess.Popen([sys.executable, *sys.argv], env={**os.environ, "SPOOLMILL_RESTART_WAIT": "20"},
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        os._exit(0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


class SystemService:
    def __init__(self, app: FastAPI, data_dir: Path):
        self.app = app
        self.data_dir = Path(data_dir)
        self.db = app.state.db
        self.manager = app.state.manager
        self.prefs = Prefs(self.db, "backup", DEFAULTS)
        self.store = BackupStore(self.data_dir, self.db)
        self.updater = Updater(self.data_dir)
        try:
            self.updater.finish_pending()   # Windows: did the installer from "Update now" work?
        except Exception:  # noqa: BLE001 - never stop the start over this
            log.exception("update result")
        self.restart = restart_process   # tests replace this
        self.restarting = False
        self.restored = self._read_restored()
        self.after_backup = []           # fn(entry) after each backup, e.g. the off-site copy (app/offsite)
        self.notices = []                # fn() -> problem text or None, shown like a failed backup

    def _read_restored(self) -> dict | None:
        f = self.data_dir / RESTORED_MARK
        if not f.is_file():
            return None
        try:
            info = json.loads(f.read_text())
        except ValueError:
            info = None
        f.unlink(missing_ok=True)
        return info

    def push(self, **msg):
        self.manager.broadcast({"type": "system.update", **msg})

    # ---- backups ---------------------------------------------------------
    def copy_out(self, entry: dict) -> str | None:
        """Copy a backup to the extra folder (USB/NAS). Returns an error text or None."""
        target = (self.prefs.get("copy_to") or "").strip()
        if not target:
            return None
        dst = Path(target).expanduser()
        if not dst.is_dir():
            return tr("The folder {folder} does not exist (is the USB stick plugged in?).", folder=target)
        try:
            shutil.copy2(self.store.dir / entry["name"], dst / entry["name"])
            keep = max(int(self.prefs.get("keep") or 14), 1)
            # spoolmill-… sorts after the older printfarm-… copies, so the newest come first
            copies = sorted((p for p in dst.glob("*-auto.zip") if NAME_RE.match(p.name)), key=lambda p: p.name, reverse=True)
            for old in copies[keep:]:
                old.unlink(missing_ok=True)
        except OSError as e:
            return tr("Copying to {folder} failed: {error}", folder=target, error=e.strerror or e)
        return None

    async def backup(self, kind: str, include_files: bool | None = None) -> dict:
        inc = self.prefs.get("include_files") if include_files is None else include_files
        entry = await asyncio.to_thread(self.store.create, kind, bool(inc))
        err = await asyncio.to_thread(self.copy_out, entry)
        if err:
            entry["copy_error"] = err
        for fn in self.after_backup:
            fn(entry)
        self.push(backups=True)
        return entry

    async def nightly(self, now: datetime | None = None) -> dict | None:
        """Take the automatic backup once a day after the chosen time."""
        now = now or datetime.now()
        p = self.prefs.all()
        if not p["auto"] or p["last_auto_day"] == now.strftime("%Y-%m-%d"):
            return None
        try:
            hh, mm = (int(x) for x in str(p["time"]).split(":"))
        except ValueError:
            hh, mm = 3, 30
        if (now.hour, now.minute) < (hh, mm):
            return None
        self.prefs.update({"last_auto_day": now.strftime("%Y-%m-%d")})
        try:
            entry = await self.backup("auto")
            await asyncio.to_thread(self.store.prune, int(p["keep"] or 14), "auto")
            self.prefs.update({"last_error": entry.get("copy_error", ""), "last_error_at": time.time() if entry.get("copy_error") else 0})
            return entry
        except BackupError as e:
            self.prefs.update({"last_error": str(e), "last_error_at": time.time()})
            self.push(backups=True)
            log.warning("Automatic backup failed: %s", e)
            return None

    async def loop(self):
        last_check = 0.0
        await asyncio.sleep(20)
        while True:
            try:
                await self.nightly()
                if (self.prefs.get("check_updates")
                        and time.time() - last_check > UPDATE_CHECK_S and self.updater.status["state"] == "idle"):
                    last_check = time.time()
                    try:
                        info = await asyncio.to_thread(self.updater.check_any)
                        if info["available"]:
                            self.push(check=info)
                    except UpdateError as e:
                        log.info("Update check failed: %s", e)
                self.auto_update()
                if self.updater.status.get("installer") and self.updater.status["state"] == "restarting":
                    self.updater.finish_pending()   # the installer never stopped us: show why
                    if self.updater.status["state"] == "failed":
                        self.push(status=self.updater.status)
            except Exception:  # noqa: BLE001 - keep the loop alive
                log.exception("system loop")
            await asyncio.sleep(60)

    # ---- restart / update ------------------------------------------------
    def auto_update(self, now: datetime | None = None) -> bool:
        """"Install new versions by itself": at night, when a check found one and nothing blocks it."""
        now = now or datetime.now()
        up = self.updater.last_check or {}
        if (not self.prefs.get("auto_update") or self.updater.kind not in ONE_CLICK or now.hour not in AUTO_UPDATE_HOURS
                or self.updater.status["state"] != "idle" or not up.get("available") or up.get("blocked")):
            return False
        if self.updater.load_state().get("auto_failed") == self._update_key(up):
            return False   # tried this version at night already and it failed: leave it to the owner
        log.info("Installing the new version by itself")
        self.start_update(auto=True)
        return True

    @staticmethod
    def _update_key(up: dict) -> str:
        first = (up.get("changes") or [{}])[0].get("commit") or ""
        return f"{up.get('new_version') or ''}:{first}"

    def start_update(self, auto: bool = False) -> dict:
        """Run the update in the background (call from the event loop)."""
        loop = asyncio.get_running_loop()

        def progress(st):
            loop.call_soon_threadsafe(lambda: self.push(status=st))

        def make_backup():
            return asyncio.run_coroutine_threadsafe(self.backup("before-update", True), loop).result()

        async def run():
            try:
                res = await asyncio.to_thread(self.updater.update, make_backup, progress)
            except (UpdateError, BackupError) as e:
                self.updater.status = {"state": "failed", "error": str(e), "step": self.updater.status.get("step"),
                                       "steps": self.updater.status.get("steps", [])}
                if auto:
                    self.updater.save_state(auto_failed=self._update_key(self.updater.last_check or {}))
                self.push(status=self.updater.status)
                return
            self.push(restarting=True, reason="update")
            if not res.get("installer"):   # Windows: the installer stops and starts Spoolmill itself
                self.schedule_restart()

        self.updater.status = {"state": "updating", "step": "check", "steps": [], "started_at": time.time()}
        asyncio.create_task(run())
        return self.updater.status

    def schedule_restart(self, delay: float = 1.0):
        """Restart after the HTTP response has gone out."""
        if self.restarting:
            return
        self.restarting = True
        try:
            with self.db.lock:
                self.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:  # noqa: BLE001
            pass
        asyncio.get_running_loop().call_later(delay, self.restart)

    def overview(self) -> dict:
        backups = self.store.list()
        usage = shutil.disk_usage(self.data_dir)
        last = next((b for b in backups if b["kind"] != "uploaded"), None)
        st = self.updater.load_state()
        return {
            **self.updater.current(),
            "settings": {k: v for k, v in self.prefs.all().items() if not k.startswith("last_")},
            "last_error": self.prefs.get("last_error") or None,
            "last_backup": last,
            "backup_count": len(backups),
            "backups_bytes": sum(b["size"] for b in backups),
            "disk_free": usage.free,
            "update": self.updater.last_check,
            "update_status": self.updater.status,
            "can_rollback": bool(st.get("previous")) and self.updater.kind == "git",
            "previous_version": st.get("previous_version"),
            "updated_at": st.get("updated_at"),
            "restored": self.restored,
            "data_dir": str(self.data_dir.resolve()),
            "python": sys.version.split()[0],
        }


def create_router(app: FastAPI, data_dir: Path) -> APIRouter:
    svc = SystemService(app, data_dir)
    app.state.system = svc

    def fail(e: Exception, code: int = 400):
        raise HTTPException(code, str(e))

    @asynccontextmanager
    async def lifespan(_app):
        task = None if os.environ.get("SPOOLMILL_NO_SYSTEM_LOOP") else asyncio.create_task(svc.loop())
        yield
        if task:
            task.cancel()

    r = APIRouter(prefix="/api/system", lifespan=lifespan)

    @r.get("")
    def overview():
        return svc.overview()

    @r.get("/notice")
    def notice():
        """Small and cheap: what the dashboard should mention (new version, failed backup)."""
        up = svc.updater.last_check
        return {
            "version": __version__,
            "install": svc.updater.kind,
            "one_click": svc.updater.kind in ONE_CLICK,
            "releases_url": RELEASES_URL,
            "update": up if up and up.get("available") else None,
            "checked_at": (up or {}).get("checked_at"),
            "backup_error": svc.prefs.get("last_error") or next((m for m in (fn() for fn in svc.notices) if m), None),
            "restored": svc.restored,
        }

    @r.put("/settings")
    def put_settings(values: dict):
        if "time" in values:
            try:
                hh, mm = (int(x) for x in str(values["time"]).split(":"))
                assert 0 <= hh < 24 and 0 <= mm < 60
                values["time"] = f"{hh:02d}:{mm:02d}"
            except (ValueError, AssertionError):
                raise HTTPException(400, tr("Write the time as HH:MM, for example 03:30."))
        if "keep" in values:
            try:
                values["keep"] = max(1, min(int(values["keep"]), 365))
            except (TypeError, ValueError):
                raise HTTPException(400, tr("The number of backups must be a number."))
        if (values.get("copy_to") or "").strip():
            p = Path(values["copy_to"].strip()).expanduser()
            if not p.is_dir():
                raise HTTPException(400, tr("The folder {folder} does not exist on the server. Plug in the USB stick, or check the path.", folder=p))
            if not os.access(p, os.W_OK):
                raise HTTPException(400, tr("Spoolmill is not allowed to write in {folder}.", folder=p))
            values["copy_to"] = str(p)
        svc.prefs.update({k: v for k, v in values.items() if not k.startswith("last_")})
        return svc.overview()

    # ---- backups -----------------------------------------------------
    @r.get("/backups")
    def list_backups():
        return svc.store.list()

    @r.post("/backups", status_code=201)
    async def create_backup(body: CreateIn | None = None):
        try:
            return await svc.backup(body.kind if body else "manual", body.include_files if body else None)
        except BackupError as e:
            fail(e, 409)

    @r.get("/backups/{name}")
    def download_backup(name: str):
        try:
            path = svc.store.path(name)
        except BackupError as e:
            fail(e, 404)
        return FileResponse(path, media_type="application/zip", filename=name)

    @r.delete("/backups/{name}", status_code=204)
    def delete_backup(name: str):
        try:
            svc.store.delete(name)
        except BackupError as e:
            fail(e, 404)
        svc.push(backups=True)

    @r.post("/backups/upload", status_code=201)
    async def upload_backup(file: UploadFile = File(...)):
        tmpdir = Path(tempfile.mkdtemp(dir=svc.data_dir, prefix="tmp-upload-"))
        try:
            path = tmpdir / "upload.zip"
            with open(path, "wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, file.file, fh)
            entry = await asyncio.to_thread(svc.store.add_upload, path)
        except BackupError as e:
            fail(e)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        svc.push(backups=True)
        return entry

    @r.post("/backups/{name}/restore")
    async def restore_backup(name: str):
        if svc.updater.status["state"] == "updating":
            raise HTTPException(409, tr("Wait until the update is done."))
        try:
            await asyncio.to_thread(svc.store.check, svc.store.path(name))
            safety = await svc.backup("before-restore", True)
            manifest = await asyncio.to_thread(svc.store.stage_restore, name)
        except BackupError as e:
            fail(e)
        svc.push(restarting=True, reason="restore")
        svc.schedule_restart()
        return {"restarting": True, "safety_backup": safety["name"], "restored": manifest}

    # ---- update ------------------------------------------------------
    @r.post("/update/check")
    async def check_update():
        if svc.updater.status["state"] == "updating":
            return svc.updater.last_check or {}
        if svc.updater.status["state"] == "failed":
            svc.updater.status = {"state": "idle"}  # a new check starts over
        try:
            return await asyncio.to_thread(svc.updater.check_any)
        except UpdateError as e:
            fail(e, 409)

    @r.post("/github-login")
    async def github_login(body: dict):
        try:
            await asyncio.to_thread(svc.updater.save_login, str(body.get("username", "")), str(body.get("token", "")))
            return await asyncio.to_thread(svc.updater.check)
        except UpdateError as e:
            fail(e, 409)

    @r.get("/update")
    def update_status():
        return svc.updater.status

    @r.post("/update", status_code=202)
    async def start_update():
        if svc.updater.status["state"] in ("updating", "restarting"):
            raise HTTPException(409, tr("The update is already running."))
        if svc.updater.kind not in ONE_CLICK:
            raise HTTPException(409, tr("One-click update works when Spoolmill was installed with install.sh or git."))
        return svc.start_update()

    @r.post("/update/rollback")
    async def rollback():
        try:
            res = await asyncio.to_thread(svc.updater.rollback)
        except UpdateError as e:
            fail(e, 409)
        svc.push(restarting=True, reason="rollback")
        svc.schedule_restart()
        return {"restarting": True, **res}

    @r.post("/restart")
    async def restart():
        svc.push(restarting=True, reason="restart")
        svc.schedule_restart()
        return {"restarting": True}

    return r
