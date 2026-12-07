"""/api/firmware: what firmware each printer runs, newer versions, and updating."""
from __future__ import annotations

import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, register_module
from . import da  # noqa: F401 - Danish texts
from .service import MAX_FILE, FirmwareError, FirmwareService

register_module(Module("firmware", "Printer firmware",
                       "See which firmware your printers run, get told about updates and update them safely.",
                       ("hobby", "business", "farm", "inhouse"), ready=True, order=27, icon="download"))


class CheckIn(BaseModel):
    printer_id: int | None = None


class UpdateIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=50)


class InternetIn(BaseModel):
    minutes: int = Field(30, ge=0, le=240)


class SettingsIn(BaseModel):
    auto_check: bool


class DismissIn(BaseModel):
    version: str | None = Field(None, max_length=40)


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = FirmwareService(db, manager, data_dir, state=app.state)
    app.state.firmware = svc
    notify = getattr(app.state, "notify", None)
    if notify is not None:
        def render_available(pid, d):
            return (tr("{name}: firmware update", name=d.get("name") or "Spoolmill"),
                    tr("{what} {latest} is out (you have {version}). Open Firmware in Spoolmill to update.",
                       what=tr(d.get("component") or "Printer"), latest=d.get("latest", ""), version=d.get("version") or "?"))

        def render_done(pid, d):
            if d.get("ok"):
                return (tr("{name} is updated", name=d.get("name") or "Spoolmill"), tr("{what} was updated.", what=d.get("what", "")))
            return (tr("{name}: the update didn't finish", name=d.get("name") or "Spoolmill"),
                    d.get("message") or tr("Check the printer."))
        notify.register_event("firmware_available", urgent=False, default=True, render=render_available, tags=["arrow_up"])
        notify.register_event("firmware_updated", urgent=False, default=True, render=render_done, tags=["arrow_up"])

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(prefix="/api/firmware", lifespan=lifespan)

    def fail(e: FirmwareError):
        raise HTTPException(409, str(e))

    def one(pid: int) -> dict:
        try:
            return svc.printer(pid)
        except FirmwareError as e:
            raise HTTPException(404, str(e))

    @r.get("")
    def overview():
        return svc.overview()

    @r.get("/summary")
    def summary():
        return svc.summary() if svc.enabled() else {"updates": 0, "items": []}

    @r.post("/check")
    async def check(b: CheckIn):
        if b.printer_id is not None:
            one(b.printer_id)
            try:
                await svc.check(b.printer_id, force=True)
            except FirmwareError as e:
                fail(e)
            return one(b.printer_id)
        await svc.check_all(force=True)
        return svc.overview()

    @r.put("/settings")
    def settings(b: SettingsIn):
        svc.prefs.update({"auto_check": b.auto_check})
        return {"auto_check": b.auto_check}

    @r.get("/printers/{pid}")
    def printer(pid: int):
        return one(pid)

    @r.post("/printers/{pid}/update")
    async def update(pid: int, b: UpdateIn):
        one(pid)
        try:
            await svc.update(pid, b.ids or None)
        except FirmwareError as e:
            fail(e)
        return one(pid)

    @r.post("/printers/{pid}/dismiss")
    def dismiss(pid: int, b: DismissIn):
        one(pid)
        svc.dismiss(pid, b.version)
        return one(pid)

    @r.post("/printers/{pid}/file")
    async def put_file(pid: int, file: UploadFile = File(...)):
        one(pid)
        tmp = Path(data_dir) / "tmp-firmware"
        tmp.mkdir(parents=True, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=tmp, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(file.file, out, 1 << 20)
            if os.path.getsize(path) > MAX_FILE:
                raise HTTPException(413, tr("The file is too big"))
            try:
                await svc.put_file(pid, Path(path), file.filename or "")
            except FirmwareError as e:
                fail(e)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return one(pid)

    @r.post("/printers/{pid}/fetch-file")
    async def fetch_file(pid: int):
        one(pid)
        try:
            await svc.fetch_and_put(pid)
        except FirmwareError as e:
            fail(e)
        return one(pid)

    @r.post("/internet")
    async def internet(b: InternetIn):
        try:
            if b.minutes == 0:
                await svc.close_internet()
            else:
                await svc.open_internet(b.minutes)
        except FirmwareError as e:
            fail(e)
        return svc.internet()

    return r
