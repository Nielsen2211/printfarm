"""Which picture each printer shows, and the local cache of downloaded and uploaded pictures.

Files live in ``<data>/printer_pictures`` so backups include them:
``models/<picture key>.<ext>`` (maker photos, shared by printers of the same model), ``own/<printer id>.<ext>``
(the owner's photo or a picture from an address they gave). Settings: ``Prefs`` key ``pictures.*``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

from ..prefs import Prefs
from . import catalog
from .fetch import PictureError, candidates, trim, fetch_model_picture, fetch_url_picture

log = logging.getLogger(__name__)

EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/avif": "avif"}
CTYPE = {v: k for k, v in EXT.items()}
RETRY_S = 6 * 3600  # a maker shop that failed is asked again after this
CHOICES = ("auto", "off", "own")  # or a catalog model key


class PictureService:
    def __init__(self, db, manager, data_dir: Path, fetcher=fetch_model_picture, url_fetcher=fetch_url_picture,
                 lister=candidates):
        self.db, self.manager = db, manager
        self.root = Path(data_dir) / "printer_pictures"
        (self.root / "models").mkdir(parents=True, exist_ok=True)
        (self.root / "own").mkdir(parents=True, exist_ok=True)
        self.prefs = Prefs(db, "pictures", {"official": True, "printers": {}})
        self.fetcher, self.url_fetcher, self.lister = fetcher, url_fetcher, lister
        self.auto_download = not os.environ.get("SPOOLMILL_NO_PICTURE_DOWNLOADS")  # tests
        self._meta_path = self.root / "models.json"
        self.meta: dict = self._load_meta()
        self._settings: dict | None = None
        self._busy: dict[str, asyncio.Task] = {}
        manager.add_view_extra("picture", self.view)
        manager.events.subscribe(self._on_event)

    # ---- settings ---------------------------------------------------
    def settings(self) -> dict:
        if self._settings is None:
            self._settings = self.prefs.all()
        return self._settings

    def printer_settings(self, pid: int) -> dict:
        return {"choice": "auto", "combo": None, **(self.settings()["printers"].get(str(pid)) or {})}

    def set_official(self, on: bool):
        self.prefs.update({"official": bool(on)})
        self._settings = None
        self._touch_all()

    def set_printer(self, pid: int, **values):
        printers = dict(self.settings()["printers"])
        cur = self.printer_settings(pid)
        cur.update({k: v for k, v in values.items() if k in ("choice", "combo", "source")})
        printers[str(pid)] = cur
        self.prefs.update({"printers": printers})
        self._settings = None
        self.manager.touch(pid)

    # ---- which picture -------------------------------------------------
    def _row_state(self, pid: int):
        rt = self.manager.printers.get(pid)
        row = rt.row if rt else self.db.get_printer(pid)
        extra = rt.state.extra if rt and rt.state else {}
        return row, extra or {}

    def model_for(self, pid: int) -> tuple[catalog.Model | None, bool]:
        row, extra = self._row_state(pid)
        if row is None:
            return None, False
        s = self.printer_settings(pid)
        m = catalog.BY_KEY.get(s["choice"]) or (catalog.match(row["model"] or "", row["kind"]) if s["choice"] in ("auto", "own") else None)
        if m is None:
            return None, False
        combo = s["combo"] if s["combo"] is not None else catalog.wants_combo(row["model"] or "", extra)
        return m, bool(combo and m.combo)

    def view(self, pid: int) -> dict | None:
        """``picture`` in every printer view: what to show and where it comes from (cheap: no I/O but stat)."""
        s = self.printer_settings(pid)
        m, combo = self.model_for(pid)
        base = {"choice": s["choice"], "model": m.key if m else None, "combo": combo,
                "name": (m.combo if combo else m.name) if m else None, "brand": m.brand if m else None,
                "official": bool(self.settings()["official"])}
        if s["choice"] == "off":
            return {**base, "url": None, "source": None, "status": "off"}
        own = self._own_file(pid)
        if s["choice"] == "own" and own:
            return {**base, "url": f"/api/pictures/{pid}/image?v={int(own.stat().st_mtime)}", "source": s.get("source") or "own",
                    "status": "ok"}
        if m is None:
            return {**base, "url": None, "source": None, "status": "unknown"}
        if not self.settings()["official"]:
            return {**base, "url": None, "source": None, "status": "off"}
        key = catalog.picture_key(m, combo)
        f = self._model_file(key)
        if f:
            return {**base, "url": f"/api/pictures/{pid}/image?v={int(f.stat().st_mtime)}", "source": "maker", "status": "ok",
                    "from": self.meta.get(key, {}).get("url")}
        info = self.meta.get(key) or {}
        failed = info.get("failed_at") and time.time() - info["failed_at"] < RETRY_S
        if not failed:
            self._schedule(key, m, combo)
        return {**base, "url": None, "source": None, "status": "failed" if failed else "loading"}

    def image_path(self, pid: int) -> tuple[Path, str] | None:
        v = self.view(pid)
        if not v or not v.get("url"):
            return None
        f = self._own_file(pid) if v["source"] in ("own", "url") else self._model_file(catalog.picture_key(
            catalog.BY_KEY[v["model"]], v["combo"]))
        return (f, CTYPE.get(f.suffix[1:], "application/octet-stream")) if f else None

    def model_image(self, model_text: str, kind: str = "") -> tuple[Path, str] | None:
        """The maker's picture of a model before the printer is added (the "found on your network" list).
        Starts the download when it isn't cached yet; the list asks again on its next redraw."""
        m = catalog.match(model_text, kind)
        if m is None or not self.settings()["official"]:
            return None
        key = catalog.picture_key(m, False)
        f = self._model_file(key)
        if f:
            return f, CTYPE.get(f.suffix[1:], "application/octet-stream")
        info = self.meta.get(key) or {}
        if not (info.get("failed_at") and time.time() - info["failed_at"] < RETRY_S):
            self._schedule(key, m, False)
        return None

    # ---- downloads ---------------------------------------------------
    def _schedule(self, key: str, m: catalog.Model, combo: bool):
        if key in self._busy or not self.auto_download:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._busy[key] = loop.create_task(self._download(key, m, combo))

    async def _download(self, key: str, m: catalog.Model, combo: bool) -> bool:
        try:
            data, ctype, url = await self.fetcher(m, combo)
            data, ctype = trim(data, ctype)
            for old in (self.root / "models").glob(f"{key}.*"):
                old.unlink(missing_ok=True)
            (self.root / "models" / f"{key}.{EXT[ctype]}").write_bytes(data)
            self.meta[key] = {"url": url, "fetched_at": time.time()}
            ok = True
        except PictureError as e:
            log.info("no maker picture for %s: %s", key, e)
            self.meta[key] = {"failed_at": time.time(), "error": str(e)}
            ok = False
        except Exception:  # noqa: BLE001
            log.exception("maker picture %s failed", key)
            self.meta[key] = {"failed_at": time.time(), "error": "unexpected"}
            ok = False
        finally:
            self._busy.pop(key, None)
        self._save_meta()
        self._touch_all()
        return ok

    async def retry(self, pid: int) -> bool:
        m, combo = self.model_for(pid)
        if m is None:
            return False
        key = catalog.picture_key(m, combo)
        self.meta.pop(key, None)
        for old in (self.root / "models").glob(f"{key}.*"):
            old.unlink(missing_ok=True)
        if key in self._busy:
            await self._busy[key]
            return bool(self._model_file(key))
        return await self._download(key, m, combo)

    async def choices(self, pid: int) -> list[str]:
        """The maker's other product photos of this model, for "Choose another picture"."""
        m, combo = self.model_for(pid)
        return await self.lister(m, combo) if m else []

    async def pick(self, pid: int, url: str):
        """Use this maker photo for every printer of the model (saved like the automatic one)."""
        m, combo = self.model_for(pid)
        if m is None:
            raise PictureError("Choose the printer model first")
        data, ctype = trim(*(await self.url_fetcher(url)))
        key = catalog.picture_key(m, combo)
        for old in (self.root / "models").glob(f"{key}.*"):
            old.unlink(missing_ok=True)
        (self.root / "models" / f"{key}.{EXT[ctype]}").write_bytes(data)
        self.meta[key] = {"url": url, "fetched_at": time.time(), "picked": True}
        self._save_meta()
        if self.printer_settings(pid)["choice"] in ("own", "off"):
            self.set_printer(pid, choice="auto")
        self._touch_all()

    async def wait_idle(self):
        while self._busy:
            await asyncio.gather(*list(self._busy.values()), return_exceptions=True)

    async def save_own(self, pid: int, data: bytes, ctype: str, source: str = "own"):
        for old in (self.root / "own").glob(f"{pid}.*"):
            old.unlink(missing_ok=True)
        (self.root / "own" / f"{pid}.{EXT[ctype]}").write_bytes(data)
        self.set_printer(pid, choice="own", source=source)

    async def save_from_url(self, pid: int, url: str):
        data, ctype = await self.url_fetcher(url)
        await self.save_own(pid, data, ctype, source="url")

    def remove_own(self, pid: int):
        for old in (self.root / "own").glob(f"{pid}.*"):
            old.unlink(missing_ok=True)
        if self.printer_settings(pid)["choice"] == "own":
            self.set_printer(pid, choice="auto", source=None)
        else:
            self.manager.touch(pid)

    # ---- helpers -----------------------------------------------------
    def _own_file(self, pid: int) -> Path | None:
        return next(iter(sorted((self.root / "own").glob(f"{pid}.*"))), None)

    def _model_file(self, key: str) -> Path | None:
        return next(iter(sorted((self.root / "models").glob(f"{key}.*"))), None)

    def _load_meta(self) -> dict:
        try:
            return json.loads(self._meta_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save_meta(self):
        try:
            self._meta_path.write_text(json.dumps(self.meta, indent=1))
        except OSError:
            log.warning("could not save %s", self._meta_path)

    def _touch_all(self):
        for row in self.db.list_printers():
            self.manager.touch(row["id"])

    def _on_event(self, event: str, pid: int, data: dict):
        if event == "printer_removed":
            for old in (self.root / "own").glob(f"{pid}.*"):
                old.unlink(missing_ok=True)
            printers = dict(self.settings()["printers"])
            if printers.pop(str(pid), None) is not None:
                self.prefs.update({"printers": printers})
                self._settings = None
