"""/api/gridfinity: make Gridfinity bins and baseplates with Gridfinity Rebuilt and OpenSCAD."""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..i18n import tr
from . import da  # noqa: F401 - Danish texts
from . import params as P
from .engine import OpenScadError, check_platform
from .service import GridfinityService


class MakeIn(BaseModel):
    kind: Literal["bin", "baseplate"]
    params: dict = Field(default_factory=dict)
    replace: bool = False     # live preview: stop a part still being made and make this one instead


class SaveIn(BaseModel):
    queue: bool = False
    copies: int = Field(1, ge=1, le=1000)
    printer_id: int | None = None


class PathIn(BaseModel):
    path: str = Field("", max_length=1000)


def create_router(app: FastAPI, data_dir: Path) -> APIRouter:
    manager = app.state.manager
    settings = app.state.settings
    svc = GridfinityService(data_dir, settings, getattr(app.state, "library", None),
                            getattr(app.state, "queue", None), manager.broadcast)
    app.state.gridfinity = svc
    r = APIRouter(prefix="/api/gridfinity")

    def say(e: Exception):
        if isinstance(e, P.ParamError):
            return tr(str(e), **{k: tr(v) if isinstance(v, str) else v for k, v in e.kw.items()})
        return str(e)

    @r.get("/status")
    def status():
        st = svc.engine.status()
        st["path"] = settings.get("gridfinity.openscad", "") or ""
        st["defaults"] = {"bin": P.BIN_DEFAULTS, "baseplate": P.PLATE_DEFAULTS}
        st["limits"] = {"grid": P.MAX_GRID, "units": P.MAX_UNITS, "div": P.MAX_DIV, "grid_mm": P.GRID_MM,
                        "unit_mm": P.UNIT_MM, "lip_mm": P.LIP_MM}
        busy = svc.busy()
        st["busy"] = svc.view(busy) if busy else None
        return st

    @r.post("/install", status_code=202)
    async def install():
        if svc.engine.install_state.get("running"):
            raise HTTPException(409, tr("OpenSCAD is already being installed"))
        ok, reason = check_platform()
        if not ok:
            raise HTTPException(400, reason)

        async def run():
            with contextlib.suppress(OpenScadError):
                await svc.engine.install()
            manager.broadcast({"type": "gridfinity.installed", "status": svc.engine.status()})
        svc.engine.install_state.update(running=True, step="download", percent=0, error="")
        asyncio.create_task(run())
        return svc.engine.status()

    @r.delete("/install", status_code=204)
    def remove():
        if svc.engine.install_state.get("running"):
            raise HTTPException(409, tr("OpenSCAD is being installed"))
        svc.engine.remove()

    @r.put("/path")
    def set_path(p: PathIn):
        path = p.path.strip()
        if path and not Path(path).is_file():
            raise HTTPException(400, tr("There is no program at that path"))
        settings.set("gridfinity.openscad", path)
        svc.engine.find(fresh=True)
        return status()

    @r.post("/make", status_code=202)
    async def make(body: MakeIn):
        try:
            return svc.make(body.kind, body.params, replace=body.replace)
        except (P.ParamError, OpenScadError) as e:
            raise HTTPException(400, say(e))

    @r.get("/jobs/{jid}")
    def job(jid: str):
        j = svc.jobs.get(jid)
        if not j:
            raise HTTPException(404, tr("The part is gone. Make it again."))
        return svc.view(j)

    @r.get("/jobs/{jid}/model.stl")
    def model(jid: str):
        p = svc.stl(jid)
        if not p:
            raise HTTPException(404, tr("The part is gone. Make it again."))
        return FileResponse(p, media_type="model/stl", filename=svc.jobs[jid]["name"])

    @r.post("/jobs/{jid}/save", status_code=201)
    def save(jid: str, body: SaveIn):
        try:
            return svc.save(jid, to_queue=body.queue, copies=body.copies, printer_id=body.printer_id)
        except OpenScadError as e:
            raise HTTPException(400 if svc.jobs.get(jid) else 404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    return r
