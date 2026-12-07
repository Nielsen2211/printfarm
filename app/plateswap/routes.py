"""REST API for automatic plate changers: /api/plateswap/..."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, register_module
from . import da  # noqa: F401  (Danish texts)
from .service import DEVICES, PlateSwapService

register_module(Module("plateswap", "Automatic plate swap",
                       "Printers with a plate changer (SwapMod, PlateCycler, 3D-Printomat …) keep printing from the queue all night.",
                       ("farm",), ready=True, order=35, icon="swap"))


class ConfigIn(BaseModel):
    device: str
    method: str | None = None
    command: str = Field("", max_length=2000)
    capacity: int | None = Field(None, ge=0, le=500)
    plates_left: int | None = Field(None, ge=0, le=500)
    wait_s: int | None = Field(None, ge=0, le=3600)
    enabled: bool = True


class RefillIn(BaseModel):
    plates: int | None = Field(None, ge=0, le=500)


def create_router(app, db, manager) -> APIRouter:
    svc = PlateSwapService(db, manager)
    app.state.plateswap = svc
    notify = getattr(app.state, "notify", None)
    if notify is not None:
        def name(pid):
            p = db.get_printer(pid)
            return p["name"] if p else "Spoolmill"
        notify.register_event("plates_empty", urgent=False, default=True, tags=["inbox_tray"], render=lambda pid, d: (
            tr("{name}: out of empty plates", name=name(pid)),
            tr("The plate changer has used all its plates. Empty the finished plates, load clean ones and press Refilled.")))
        notify.register_event("plate_swap_failed", urgent=True, default=True, tags=["warning"], render=lambda pid, d: (
            tr("{name}: plate swap failed", name=name(pid)),
            tr("The plate changer did not run ({error}). Check the printer and clear the plate by hand.", error=d.get("error") or "?")))

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(prefix="/api/plateswap", lifespan=lifespan)

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.get("/devices")
    def devices():
        return [{"key": k, **v} for k, v in DEVICES.items()]

    @r.get("/printers")
    def printers():
        return svc.all()

    @r.get("/printers/{pid}")
    def get(pid: int):
        v = svc.view(pid)
        if v is None:
            raise HTTPException(404, tr("This printer has no plate changer"))
        return v

    @r.put("/printers/{pid}")
    def put(pid: int, b: ConfigIn):
        return guard(svc.configure, pid, b.device, b.method, b.command, b.capacity, b.wait_s, b.enabled, b.plates_left)

    @r.delete("/printers/{pid}", status_code=204)
    def delete(pid: int):
        svc.remove(pid)

    @r.post("/printers/{pid}/refill")
    def refill(pid: int, b: RefillIn):
        return guard(svc.refill, pid, b.plates)

    @r.post("/printers/{pid}/swap")
    async def swap_now(pid: int):
        """Run the changer now (e.g. after clearing a failed print by hand is not wanted)."""
        v = svc.view(pid)
        if v is None:
            raise HTTPException(404, tr("This printer has no plate changer"))
        rt = manager.printers.get(pid)
        if not rt or not rt.row["plate_clear_pending"]:
            raise HTTPException(409, tr("There is no finished plate to swap"))
        if v["method"] != "command":
            raise HTTPException(409, tr("This plate changer swaps at the end of each print file. Clear the plate by hand instead."))
        await svc.swap(pid)
        return svc.view(pid)

    @r.get("/log")
    def log(printer_id: int | None = None, limit: int = 50):
        return svc.log(printer_id, max(1, min(limit, 500)))

    return r
