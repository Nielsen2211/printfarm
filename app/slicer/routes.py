"""/api/slicer: OrcaSlicer install, presets and slicing files from the library."""
from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, is_enabled, register_module
from . import da  # noqa: F401 - Danish texts
from . import tuning as T
from .autoslice import AutoSlice
from .engine import SlicerError, check_platform
from .preview import Previews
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
    walls: int | None = Field(None, ge=1, le=20)
    brim: str = "auto"
    extra: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    profile: str = Field("", max_length=20)
    spool_id: int | None = None
    copies: int = Field(1, ge=1, le=50)
    plate: int = Field(0, ge=0, le=200)
    use_file_settings: bool = False
    # from the plate view: {"m": [9 numbers, turn and size], "c": [x, y] middle on the plate}
    place: dict | None = None


class ProfileIn(BaseModel):
    name: str = Field(..., max_length=60)
    supports: str = "off"
    infill: int | None = Field(None, ge=0, le=100)
    walls: int | None = Field(None, ge=1, le=20)
    brim: str = "auto"
    extra: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class PathIn(BaseModel):
    path: str = Field("", max_length=500)


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v)


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = SliceService(db, manager, app.state.library, data_dir, app.state.settings)
    app.state.slicer = svc
    svc.on_change = lambda job: manager.broadcast({"type": "slicer.update", "job": job})
    queue = getattr(app.state, "queue", None)
    if queue is not None:      # 3D models in the print queue are sliced for the printer that gets them
        queue.set_slicer(AutoSlice(svc, app.state.library, lambda: is_enabled(db, "slicer")))

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        with contextlib.suppress(Exception):
            ids = {r["id"] for r in db.query("SELECT id FROM library_files")}
            await asyncio.to_thread(previews.prune, ids)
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
                              p.copies, p.plate, p.use_file_settings, place=p.place, walls=p.walls, brim=p.brim,
                              extra={k: _text(v) for k, v in p.extra.items()}, profile=p.profile,
                              spool_id=p.spool_id)
        except SlicerError as e:
            fail(e)

    # ---------------------------------------------------------- own settings
    profiles = T.Profiles(app.state.settings)

    @r.get("/api/slicer/tuning")
    def tuning():
        """The settings the slice dialog offers under "More settings", and the owner's saved sets."""
        return {**T.spec(), "profiles": profiles.all()}

    def save_profile(p: ProfileIn, pid: str | None = None):
        data = p.model_dump()
        data["extra"] = {k: _text(v) for k, v in p.extra.items()}
        try:
            return profiles.save(data, pid)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError:
            raise HTTPException(404, tr("Not found"))

    @r.post("/api/slicer/profiles", status_code=201)
    def add_profile(p: ProfileIn):
        return save_profile(p)

    @r.put("/api/slicer/profiles/{pid}")
    def change_profile(pid: str, p: ProfileIn):
        return save_profile(p, pid)

    @r.delete("/api/slicer/profiles/{pid}", status_code=204)
    def delete_profile(pid: str):
        if not profiles.delete(pid):
            raise HTTPException(404, tr("Not found"))

    previews = Previews(svc.engine.root / "preview")

    def gcode_file(fid: int):
        f = app.state.library.get(fid)
        if not f:
            raise HTTPException(404, tr("File not found"))
        return f, app.state.library.path(f)

    @r.get("/api/slicer/preview/{fid}")
    async def preview(fid: int):
        """Layer index of a G-code file (or a sliced .gcode.3mf) for the layer view."""
        f, path = gcode_file(fid)
        data = await asyncio.to_thread(previews.index, fid, path, f["filename"])
        if data is None:
            raise HTTPException(409, tr("This file has no G-code to show"))
        return data

    @r.get("/api/slicer/preview/{fid}/layers")
    async def preview_layers(fid: int, start: int = 0, end: int = 1):
        f, path = gcode_file(fid)
        data = await asyncio.to_thread(previews.chunk, fid, path, start, end)
        return Response(data, media_type="application/octet-stream", headers={"Cache-Control": "private, max-age=3600"})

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
