"""Off-site backup: send each backup to a second place (network folder, S3, WebDAV) so it survives a broken computer.

Off by default. When it is on, every manual and nightly backup is copied there in the background right after it is
made, the newest ``keep`` copies are kept there, and a failed copy is tried again every hour. Backups that are there
can be fetched back into the local list and restored with the normal restore (also on a fresh install).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import threading
import time
from pathlib import Path

from ..i18n import tr
from ..prefs import Prefs
from ..system.backup import NAME_RE, BackupError
from ..vault import VaultError
from .targets import KINDS, SECRET_KEYS, Target, TargetError, make_target

log = logging.getLogger(__name__)

SEND_KINDS = ("manual", "auto")   # before-update/before-restore copies stay on the machine
RETRY_S = 3600
FIELDS = {
    "smb": ("address", "username", "password"),
    "folder": ("path",),
    "s3": ("endpoint", "bucket", "folder", "region", "access_key", "secret_key"),
    "webdav": ("url", "username", "password"),
}
DEFAULTS = {
    "enabled": False,
    "kind": "smb",
    "config": {},          # per kind: {"smb": {...}, "s3": {...}}; secrets encrypted with the vault
    "keep": 14,
    "last_ok_at": 0,
    "last_ok_name": "",
    "last_error": "",
    "last_error_at": 0,
    "last_try_at": 0,
    "pending": "",         # newest local backup that still has to go
}


class OffsiteService:
    def __init__(self, app, system):
        self.db = app.state.db
        self.vault = self.db.vault
        self.system = system
        self.store = system.store
        self.prefs = Prefs(self.db, "offsite", DEFAULTS)
        self.transport = None       # tests put an httpx.MockTransport here
        self.lock = threading.Lock()
        self.busy = False
        self.loop: asyncio.AbstractEventLoop | None = None
        system.after_backup.append(self.on_backup)
        system.notices.append(self.notice)
        self._take_over_copy_to()

    # ---- settings --------------------------------------------------------
    def _take_over_copy_to(self):
        """The old "Also save a copy somewhere else" folder becomes an off-site folder target."""
        old = (self.system.prefs.get("copy_to") or "").strip()
        if not old or self.prefs.get("enabled"):
            return
        cfg = self.prefs.get("config") or {}
        cfg["folder"] = {"path": old}
        self.prefs.update({"enabled": True, "kind": "folder", "config": cfg,
                           "keep": self.system.prefs.get("keep") or 14})
        self.system.prefs.update({"copy_to": ""})

    def config(self, kind: str | None = None, secrets: bool = True) -> dict:
        kind = kind or self.prefs.get("kind")
        cfg = dict((self.prefs.get("config") or {}).get(kind) or {})
        for k in SECRET_KEYS:
            if cfg.get(k):
                if secrets:
                    try:
                        cfg[k] = self.vault.decrypt(cfg[k])
                    except VaultError:
                        cfg[k] = ""
                else:
                    cfg[k] = True    # only say that one is saved
        return cfg

    def merged(self, kind: str, values: dict) -> dict:
        """New values for one kind; an empty secret keeps the saved one."""
        if kind not in KINDS:
            raise TargetError(tr("Choose where the copy should go."))
        old = self.config(kind)
        out = {}
        for k in FIELDS[kind]:
            v = values.get(k, old.get(k, ""))
            v = v.strip() if isinstance(v, str) else ""
            if k in SECRET_KEYS and not v:
                v = old.get(k, "")
            out[k] = v
        return out

    def save(self, kind: str, values: dict, enabled: bool | None = None, keep: int | None = None):
        cfg = self.merged(kind, values)
        stored = {k: (self.vault.encrypt(v) if k in SECRET_KEYS and v else v) for k, v in cfg.items()}
        all_cfg = dict(self.prefs.get("config") or {})
        all_cfg[kind] = stored
        upd = {"kind": kind, "config": all_cfg, "last_error": "", "last_error_at": 0}
        if enabled is not None:
            upd["enabled"] = bool(enabled)
        if keep is not None:
            upd["keep"] = max(1, min(int(keep), 365))
        self.prefs.update(upd)

    def target(self, kind: str | None = None, cfg: dict | None = None) -> Target:
        kind = kind or self.prefs.get("kind")
        return make_target(kind, cfg if cfg is not None else self.config(kind), self.transport)

    def overview(self) -> dict:
        p = self.prefs.all()
        configured = {k: self.config(k, secrets=False) for k in KINDS}
        try:
            label = self.target().label if p["enabled"] else ""
        except TargetError:
            label = ""
        return {
            "enabled": p["enabled"], "kind": p["kind"], "keep": p["keep"], "config": configured, "label": label,
            "last_ok_at": p["last_ok_at"] or None, "last_ok_name": p["last_ok_name"] or None,
            "last_error": p["last_error"] or None, "last_error_at": p["last_error_at"] or None,
            "pending": p["pending"] or None, "busy": self.busy,
        }

    def notice(self) -> str | None:
        p = self.prefs.all()
        if p["enabled"] and p["last_error"]:
            return tr("The copy away from this computer failed: {error}", error=p["last_error"])
        return None

    # ---- sending -----------------------------------------------------------
    def on_backup(self, entry: dict):
        """Called by the backup service right after a backup is made (on the event loop)."""
        if not self.prefs.get("enabled") or entry.get("kind") not in SEND_KINDS:
            return
        self.prefs.update({"pending": entry["name"]})
        self.start()

    def start(self):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop:
            loop.create_task(asyncio.to_thread(self.send_pending))
        else:
            threading.Thread(target=self.send_pending, daemon=True).start()

    def send_pending(self) -> dict | None:
        """Send the pending backup and prune old copies there. Returns the result, or None if nothing to do."""
        if not self.lock.acquire(blocking=False):
            return None
        self.busy = True
        self.system.push(backups=True)
        try:
            name = self.prefs.get("pending")
            if not name or not self.prefs.get("enabled"):
                return None
            self.prefs.update({"last_try_at": time.time()})
            try:
                path = self.store.path(name)
            except BackupError:
                self.prefs.update({"pending": "", "last_error": "", "last_error_at": 0})
                return None
            try:
                t = self.target()
                t.put(path, name)
                removed = self.prune(t)
            except TargetError as e:
                log.warning("Off-site copy failed: %s", e)
                self.prefs.update({"last_error": str(e), "last_error_at": time.time()})
                return {"ok": False, "error": str(e)}
            except Exception as e:  # noqa: BLE001 - never kill the loop; show it
                log.exception("Off-site copy failed")
                self.prefs.update({"last_error": tr("Unknown error.") + f" ({e})", "last_error_at": time.time()})
                return {"ok": False, "error": str(e)}
            if self.prefs.get("pending") == name:
                self.prefs.update({"pending": ""})
            self.prefs.update({"last_ok_at": time.time(), "last_ok_name": name, "last_error": "", "last_error_at": 0})
            return {"ok": True, "name": name, "removed": removed}
        finally:
            self.busy = False
            self.lock.release()
            self.system.push(backups=True)

    def prune(self, t: Target) -> list[str]:
        """Keep the newest ``keep`` automatic copies there; manual ones are kept until the user deletes them."""
        keep = max(int(self.prefs.get("keep") or 14), 1)
        autos = [e for e in t.backups() if e["name"].endswith("-auto.zip")]
        old = [e["name"] for e in autos[keep:]]
        for n in old:
            t.delete(n)
        return old

    def send_newest(self) -> dict:
        """The "Send now" button: send the newest local backup (made by this Spoolmill)."""
        newest = next((b for b in self.store.list() if b["kind"] in SEND_KINDS and not b.get("broken")), None)
        if not newest:
            raise TargetError(tr("There is no backup yet. Press Back up now first."))
        self.prefs.update({"pending": newest["name"]})
        res = self.send_pending()
        if res is None:
            raise TargetError(tr("A copy is already on its way. Wait a moment."))
        if not res["ok"]:
            raise TargetError(res["error"])
        return res

    def retry_due(self, now: float | None = None) -> bool:
        p = self.prefs.all()
        now = now or time.time()
        return bool(p["enabled"] and p["pending"] and now - (p["last_try_at"] or 0) >= RETRY_S)

    async def loop_forever(self):
        await asyncio.sleep(30)
        while True:
            try:
                if self.retry_due():
                    await asyncio.to_thread(self.send_pending)
            except Exception:  # noqa: BLE001
                log.exception("off-site loop")
            await asyncio.sleep(300)

    # ---- fetching back -----------------------------------------------------
    def remote_list(self) -> list[dict]:
        local = {b["name"] for b in self.store.list()}
        out = self.target().backups()
        for e in out:
            e["here"] = e["name"] in local
        return out

    def fetch(self, name: str) -> dict:
        """Download one backup from there into the local list (checked like an uploaded file)."""
        if not NAME_RE.match(name or ""):
            raise TargetError(tr("Unknown backup."))
        t = self.target()
        tmp = Path(tempfile.mkdtemp(dir=self.store.data_dir, prefix="tmp-offsite-"))
        try:
            dst = tmp / name
            t.get(name, dst)
            try:
                return self.store.add_upload(dst)
            except BackupError as e:
                raise TargetError(str(e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
