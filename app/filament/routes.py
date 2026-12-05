"""REST API for filament stock: /api/filament/..."""
from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import materials
from .service import STATES, FilamentService
from ..i18n import tr

log = logging.getLogger(__name__)
TICK_S = 30


class SpoolIn(BaseModel):
    brand: str = Field("", max_length=60)
    material: str = Field(min_length=1, max_length=30)
    color_name: str = Field("", max_length=40)
    color_hex: str = Field("#888888", pattern=r"^#[0-9a-fA-F]{6}$")
    diameter: float = Field(1.75, gt=0, lt=5)
    net_weight_g: float = Field(1000, gt=0, le=50000)
    empty_spool_g: float = Field(250, ge=0, le=5000)
    remaining_g: float | None = Field(None, ge=0, le=50000)
    price: float = Field(0, ge=0)
    state: str = "sealed"
    location: str = Field("", max_length=60)
    note: str = Field("", max_length=500)


class SpoolPatch(BaseModel):
    brand: str | None = Field(None, max_length=60)
    material: str | None = Field(None, min_length=1, max_length=30)
    color_name: str | None = Field(None, max_length=40)
    color_hex: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    diameter: float | None = Field(None, gt=0, lt=5)
    net_weight_g: float | None = Field(None, gt=0, le=50000)
    empty_spool_g: float | None = Field(None, ge=0, le=5000)
    remaining_g: float | None = Field(None, ge=0, le=50000)
    price: float | None = Field(None, ge=0)
    state: str | None = None
    location: str | None = Field(None, max_length=60)
    note: str | None = Field(None, max_length=500)


class AddIn(SpoolIn):
    count: int = Field(1, ge=1, le=100)


class LoadIn(BaseModel):
    printer_id: int
    slot: int | None = Field(None, ge=0, le=255)


class UnloadIn(BaseModel):
    location: str | None = Field(None, max_length=60)


class DryIn(BaseModel):
    hours: float | None = Field(None, gt=0, le=72)
    temp: int | None = Field(None, ge=30, le=120)


class WeighIn(BaseModel):
    gross_g: float = Field(ge=0, le=50000)


class TargetIn(BaseModel):
    material: str = Field(min_length=1, max_length=30)
    color_name: str = Field("", max_length=40)
    min_spools: int = Field(ge=0, le=1000)


class UsageItem(BaseModel):
    spool_id: int | None = None
    grams: float = Field(ge=0, le=50000)
    material: str | None = None


class UsageIn(BaseModel):
    items: list[UsageItem]


class SettingsIn(BaseModel):
    low_g: float | None = Field(None, ge=0, le=5000)
    default_price_per_kg: float | None = Field(None, ge=0)
    currency: str | None = Field(None, max_length=8)
    kwh_price: float | None = Field(None, ge=0)
    printer_watts: float | None = Field(None, ge=0, le=5000)


def create_router(app, db, manager) -> APIRouter:
    svc = FilamentService(db, manager)
    app.state.filament = svc
    manager.events.subscribe(svc.on_event)

    async def ticker():
        while True:
            await asyncio.sleep(TICK_S)
            try:
                svc.tick()
            except Exception:  # noqa: BLE001
                log.exception("filament tick failed")

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        queue = getattr(app.state, "queue", None)
        if queue is not None and hasattr(queue, "add_matcher"):
            queue.add_matcher(svc.match)
        svc.tick()
        task = asyncio.create_task(ticker())
        yield
        task.cancel()

    r = APIRouter(prefix="/api/filament", lifespan=lifespan)

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def check_state(state):
        if state is not None and state not in STATES:
            raise HTTPException(400, tr("Unknown state"))

    @r.get("/overview")
    def overview():
        spools = svc.list_spools()
        return {"summary": svc.summary(), "to_fetch": svc.to_fetch(), "stock": svc.stock(),
                "printers": svc.printers_overview(), "settings": svc.prefs.all(),
                "drying": [s for s in spools if s["state"] == "drying"],
                "needs_drying": [s for s in spools if s["needs_drying"]]}

    @r.get("/materials")
    def list_materials():
        return materials.as_list()

    @r.get("/spools")
    def spools(include_empty: bool = False):
        return svc.list_spools(include_empty)

    @r.post("/spools", status_code=201)
    def add(s: AddIn):
        check_state(s.state)
        data = s.model_dump(exclude={"count"})
        if data.get("remaining_g") is None:
            data.pop("remaining_g")
        data["material"] = data["material"].strip()
        ids = svc.add(data, s.count)
        return [svc.get(i) for i in ids]

    @r.get("/spools/{sid}")
    def get(sid: int):
        s = svc.get(sid)
        if not s:
            raise HTTPException(404, tr("Spool not found"))
        return s

    @r.patch("/spools/{sid}")
    def update(sid: int, s: SpoolPatch):
        check_state(s.state)
        guard(svc.update, sid, s.model_dump(exclude_none=True))
        return svc.get(sid)

    @r.delete("/spools/{sid}", status_code=204)
    def delete(sid: int):
        svc.delete(sid)

    @r.post("/spools/{sid}/load")
    def load(sid: int, b: LoadIn):
        guard(svc.load, sid, b.printer_id, b.slot)
        return svc.get(sid)

    @r.post("/spools/{sid}/unload")
    def unload(sid: int, b: UnloadIn):
        guard(svc.unload, sid, b.location)
        return svc.get(sid)

    @r.post("/spools/{sid}/dry")
    def dry(sid: int, b: DryIn):
        guard(svc.start_drying, sid, b.hours, b.temp)
        return svc.get(sid)

    @r.post("/spools/{sid}/dry-done")
    def dry_done(sid: int):
        guard(svc.finish_drying, sid)
        return svc.get(sid)

    @r.post("/spools/{sid}/weigh")
    def weigh(sid: int, b: WeighIn):
        guard(svc.weigh, sid, b.gross_g)
        return svc.get(sid)

    @r.post("/spools/{sid}/empty")
    def empty(sid: int):
        guard(svc.set_state, sid, "empty")
        return svc.get(sid)

    @r.put("/targets")
    def target(b: TargetIn):
        svc.set_target(b.material.strip(), b.color_name.strip(), b.min_spools)
        return svc.stock()

    @r.get("/jobs/{job_id}/usage")
    def usage(job_id: int):
        return {"meta": svc.job_meta(job_id), "usage": svc.usage(job_id)}

    @r.put("/jobs/{job_id}/usage")
    def set_usage(job_id: int, b: UsageIn):
        guard(svc.set_usage, job_id, [i.model_dump() for i in b.items])
        return {"meta": svc.job_meta(job_id), "usage": svc.usage(job_id)}

    @r.get("/settings")
    def get_settings():
        return svc.prefs.all()

    @r.put("/settings")
    def put_settings(b: SettingsIn):
        svc.prefs.update(b.model_dump(exclude_none=True))
        svc._changed()
        return svc.prefs.all()

    return r
