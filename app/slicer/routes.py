"""/api/slicer: OrcaSlicer install, presets and slicing files from the library."""
from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, register_module
from . import da  # noqa: F401 - Danish texts
from .engine import SlicerError, check_platform
from .service import SliceService

register_module(Module("slicer", "Slicing",
                       "Slice 3D models (STL, 3MF, OBJ, STEP) with OrcaSlicer right in the app.",
                       ("hobby", "business", "farm", "inhouse"), ready=True, order=15, icon="layers"))


class SliceIn(BaseModel):
    file_id: int
    printer_id: int | None = None
    machine: str = Field("", max_length=200)
    process: str = Field("", max_length=200)
    filament: str = Field("", max_length=200)
    supports: str = "off"
    infill: int | None = Field(None, ge=0, le=100)
    copies: int = Field(1, ge=1, le=50)
    plate: int = Field(0, ge=0, le=200)
    use_file_settings: bool = False


class PathIn(BaseModel):
    path: str = Field("", max_length=500)


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = SliceService(db, manager, app.state.library, data_dir, app.state.settings)
    app.state.slicer = svc
    svc.on_change = lambda job: manager.broadcast({"type": "slicer.update", "job": job})

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(lifespan=lifespan)

    def fail(e: SlicerError):
        raise HTTPException(400, str(e))

    @r.get("/api/slicer/status")
    def status():
        st = svc.engine.status()
        st["jobs"] = svc.list_jobs()[:10]
        st["path"] = app.state.settings.get("slicer.path", "") or ""
        return st

    @r.post("/api/slicer/install", status_code=202)
    async def install():
        if svc.engine.install_state.get("running"):
            raise HTTPException(409, tr("OrcaSlicer is already being installed"))
        ok, reason = check_platform()
        if not ok:
            raise HTTPException(400, reason)

        async def run():
            with contextlib.suppress(SlicerError):
                await svc.engine.install()
            manager.broadcast({"type": "slicer.installed", "status": svc.engine.status()})
        svc.engine.install_state.update(running=True, step="download", percent=0, error="")
        asyncio.create_task(run())
        return svc.engine.status()

    @r.delete("/api/slicer/install", status_code=204)
    def remove():
        if svc.engine.install_state.get("running"):
            raise HTTPException(409, tr("OrcaSlicer is being installed"))
        svc.engine.remove()

    @r.put("/api/slicer/path")
    def set_path(p: PathIn):
        path = p.path.strip()
        if path and not Path(path).is_file():
            raise HTTPException(400, tr("There is no program at that path"))
        app.state.settings.set("slicer.path", path)
        svc.engine.find(fresh=True)
        return status()

    @r.post("/api/slicer/test")
    async def test():
        try:
            return await svc.self_test()
        except SlicerError as e:
            fail(e)

    @r.get("/api/slicer/options")
    def options(printer_id: int | None = None, machine: str | None = None):
        return svc.options(printer_id, machine)

    @r.get("/api/slicer/machines")
    def machines(q: str = ""):
        return svc.search_machines(q)

    @r.get("/api/slicer/jobs")
    def jobs():
        return svc.list_jobs()

    @r.post("/api/slicer/jobs", status_code=201)
    def slice_file(p: SliceIn):
        try:
            return svc.submit(p.file_id, p.machine, p.process, p.filament, p.printer_id, p.supports, p.infill,
                              p.copies, p.plate, p.use_file_settings)
        except SlicerError as e:
            fail(e)

    @r.get("/api/slicer/jobs/{jid}")
    def job(jid: int):
        j = svc.job(jid)
        if not j:
            raise HTTPException(404, tr("Not found"))
        return j

    @r.delete("/api/slicer/jobs/{jid}", status_code=204)
    def cancel(jid: int):
        if not svc.cancel(jid):
            raise HTTPException(404, tr("Not found"))

    return r
