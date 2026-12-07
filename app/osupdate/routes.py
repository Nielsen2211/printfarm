"""/api/osupdate: updates for the computer Spoolmill runs on (Raspberry Pi OS and its firmware, Debian, Ubuntu, Fedora)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..i18n import tr
from . import da  # noqa: F401 - registers the Danish texts
from .helper import HelperError
from .service import OsUpdates


class InstallIn(BaseModel):
    eeprom: bool = True


class SettingsIn(BaseModel):
    auto_check: bool


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = OsUpdates(db, manager, manager.broadcast, data_dir)
    app.state.osupdate = svc

    @asynccontextmanager
    async def lifespan(_app):
        await svc.boot()
        yield
        await svc.close()

    r = APIRouter(prefix="/api/osupdate", lifespan=lifespan)

    def fail(e: HelperError):
        raise HTTPException(409, svc.text(e.code, e.detail))

    def not_while_printing(what: str):
        busy = svc.busy_printers()
        if busy:
            raise HTTPException(409, tr(what, names=", ".join(busy)))

    @r.get("")
    async def status():
        return svc.view()

    @r.post("/check")
    async def check():
        try:
            await svc.check()
        except HelperError as e:
            fail(e)
        return svc.view()

    @r.post("/install")
    async def install(body: InstallIn | None = None):
        not_while_printing("Wait until the printers are done: {names} is printing. System updates are never installed during a print.")
        if svc.view()["running"]:
            raise HTTPException(409, tr("A system update is already running."))
        try:
            await svc.install(body.eeprom if body else True)
        except HelperError as e:
            fail(e)
        return svc.view()

    @r.post("/reboot")
    async def reboot():
        not_while_printing("Wait until the printers are done: {names} is printing. The computer is never restarted during a print.")
        try:
            await svc.reboot()
        except HelperError as e:
            fail(e)
        return {"rebooting": True}

    @r.put("/settings")
    async def settings(body: SettingsIn):
        svc.prefs.update({"auto_check": body.auto_check})
        return svc.view()

    return r
