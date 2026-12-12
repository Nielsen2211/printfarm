"""/api/generators: labels, spool labels, filament swatches and calibration towers, made with OpenSCAD.

OpenSCAD itself (install, path, status) is shared with the Gridfinity page: ``/api/gridfinity/status|install|path``.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..gridfinity.engine import OpenScadError
from ..i18n import tr
from . import catalog as C
from . import da  # noqa: F401 - Danish texts
from .service import GeneratorService


class MakeIn(BaseModel):
    generator: str = Field(..., max_length=40)
    params: dict = Field(default_factory=dict)
    replace: bool = False     # live preview: stop a model still being made and make this one instead


class SaveIn(BaseModel):
    queue: bool = False
    copies: int = Field(1, ge=1, le=1000)
    printer_id: int | None = None


def create_router(app: FastAPI, data_dir: Path) -> APIRouter:
    gf = getattr(app.state, "gridfinity", None)
    svc = GeneratorService(data_dir, gf.engine if gf else None, app.state.settings,
                           getattr(app.state, "library", None), getattr(app.state, "queue", None),
                           app.state.manager.broadcast)
    app.state.generators = svc
    r = APIRouter(prefix="/api/generators")

    def say(e: Exception) -> str:
        if isinstance(e, C.ParamError):
            return tr(str(e), **{k: tr(v) if isinstance(v, str) else v for k, v in e.kw.items()})
        return str(e)

    @r.get("")
    def generators():
        st = svc.engine.status()
        busy = svc.busy()
        return {"generators": [g.view() for g in C.REGISTRY.values()],
                "openscad": {"installed": st.get("installed"), "version": st.get("version", ""),
                             "problem": st.get("problem", "")},
                "busy": svc.view(busy) if busy else None}

    @r.post("/make", status_code=202)
    async def make(body: MakeIn):
        if not C.get(body.generator):
            raise HTTPException(404, tr("Unknown generator."))
        try:
            return svc.make(body.generator, body.params, replace=body.replace)
        except (C.ParamError, OpenScadError) as e:
            raise HTTPException(400, say(e))

    @r.get("/jobs/{jid}")
    def job(jid: str):
        j = svc.jobs.get(jid)
        if not j:
            raise HTTPException(404, tr("The model is gone. Make it again."))
        return svc.view(j)

    @r.get("/jobs/{jid}/model.stl")
    def model(jid: str):
        p = svc.stl(jid)
        if not p:
            raise HTTPException(404, tr("The model is gone. Make it again."))
        return FileResponse(p, media_type="model/stl", filename=svc.jobs[jid]["name"])

    @r.get("/jobs/{jid}/model.3mf")
    def model_3mf(jid: str):
        j = svc.jobs.get(jid)
        p = svc.made_file(jid) if j and j.get("file") else None
        if not p:
            raise HTTPException(404, tr("The model is gone. Make it again."))
        return FileResponse(p, media_type="model/3mf", filename=j["name"])

    @r.post("/jobs/{jid}/save", status_code=201)
    def save(jid: str, body: SaveIn):
        try:
            return svc.save(jid, to_queue=body.queue, copies=body.copies, printer_id=body.printer_id)
        except OpenScadError as e:
            raise HTTPException(400 if svc.jobs.get(jid) else 404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    return r
