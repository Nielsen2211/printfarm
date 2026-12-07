"""REST API for printer pictures: /api/pictures/..."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..i18n import tr
from . import catalog
from . import da  # noqa: F401  (Danish texts)
from .fetch import MAX_BYTES, PictureError, sniff
from .service import PictureService


class PrinterIn(BaseModel):
    choice: str | None = Field(None, max_length=60)  # auto | off | own | <model key>
    combo: bool | None = None
    reset_combo: bool = False  # back to automatic (from the printer's AMS / model name)


class UrlIn(BaseModel):
    url: str = Field(min_length=8, max_length=1000)


class SettingsIn(BaseModel):
    official: bool


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = PictureService(db, manager, data_dir)
    app.state.pictures = svc
    r = APIRouter(prefix="/api/pictures")

    def printer_or_404(pid: int):
        if db.get_printer(pid) is None:
            raise HTTPException(404, tr("Printer not found"))

    @r.get("/models")
    def models():
        return {"official": svc.settings()["official"],
                "models": [{"key": m.key, "brand": m.brand, "name": m.name, "combo": m.combo} for m in catalog.MODELS]}

    @r.get("/model")
    async def model_image(model: str = "", kind: str = ""):  # async: a download can start on the loop
        found = svc.model_image(model[:80], kind[:20])
        if not found:
            raise HTTPException(404, tr("No picture"))
        path, ctype = found
        return FileResponse(path, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})

    @r.put("/settings")
    def put_settings(body: SettingsIn):
        svc.set_official(body.official)
        return {"official": body.official}

    @r.get("/{pid}")
    def get_one(pid: int):
        printer_or_404(pid)
        return svc.view(pid)

    @r.put("/{pid}")
    def put_one(pid: int, body: PrinterIn):
        printer_or_404(pid)
        values = {}
        if body.choice is not None:
            if body.choice not in ("auto", "off", "own") and body.choice not in catalog.BY_KEY:
                raise HTTPException(400, tr("Unknown printer model"))
            if body.choice == "own" and not svc._own_file(pid):
                raise HTTPException(400, tr("Upload a photo first"))
            values["choice"] = body.choice
        if body.combo is not None or body.reset_combo:
            values["combo"] = None if body.reset_combo else body.combo
        svc.set_printer(pid, **values)
        return svc.view(pid)

    @r.get("/{pid}/image")
    def image(pid: int):
        found = svc.image_path(pid)
        if not found:
            raise HTTPException(404, tr("No picture"))
        path, ctype = found
        return FileResponse(path, media_type=ctype, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @r.post("/{pid}/photo")
    async def upload(pid: int, file: UploadFile = File(...)):
        printer_or_404(pid)
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(400, tr("The picture is too big (at most 6 MB)"))
        ctype = sniff(data)
        if not ctype:
            raise HTTPException(400, tr("Choose a JPG, PNG or WebP picture"))
        await svc.save_own(pid, data, ctype)
        return svc.view(pid)

    @r.post("/{pid}/from-url")
    async def from_url(pid: int, body: UrlIn):
        printer_or_404(pid)
        try:
            await svc.save_from_url(pid, body.url.strip())
        except PictureError as e:
            raise HTTPException(400, tr(str(e))) from e
        return svc.view(pid)

    @r.get("/{pid}/choices")
    async def choices(pid: int):
        printer_or_404(pid)
        return {"images": await svc.choices(pid)}

    @r.post("/{pid}/pick")
    async def pick(pid: int, body: UrlIn):
        printer_or_404(pid)
        try:
            await svc.pick(pid, body.url.strip())
        except PictureError as e:
            raise HTTPException(400, tr(str(e))) from e
        return svc.view(pid)

    @r.delete("/{pid}/photo")
    def delete_photo(pid: int):
        printer_or_404(pid)
        svc.remove_own(pid)
        return svc.view(pid)

    @r.post("/{pid}/retry")
    async def retry(pid: int):
        printer_or_404(pid)
        if not await svc.retry(pid):
            raise HTTPException(502, tr("The maker's web shop did not give a picture. Try again later, or upload your own photo."))
        return svc.view(pid)

    return r
