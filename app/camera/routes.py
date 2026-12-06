"""REST API for camera feeds: /api/camera/..."""
from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, register_module
from . import da  # noqa: F401  (Danish texts)
from .service import CameraService, source_for_url
from .sources import CameraError, local
from .hub import CameraHub

register_module(Module("camera", "Cameras", "See live pictures from the printers' cameras, also on your phone.",
                       ("hobby", "business", "farm", "inhouse"), ready=True, order=25, icon="camera"))

BOUNDARY = "pfframe"
NO_CACHE = {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"}


class CameraIn(BaseModel):
    mode: str | None = Field(None, pattern="^(auto|url|off)$")
    url: str | None = Field(None, max_length=500)
    rotate: int | None = None
    flip_h: bool | None = None
    flip_v: bool | None = None


class TestIn(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    printer_id: int | None = None  # fill a masked password from this printer's stored address


class PrefsIn(BaseModel):
    dashboard: bool | None = None


def create_router(app, db, manager) -> APIRouter:
    svc = CameraService(db, manager)
    app.state.camera = svc
    r = APIRouter(prefix="/api/camera")

    async def cam_or_404(pid: int, refresh: bool = False):
        cam = await svc.camera(pid, refresh)
        if cam is None:
            raise HTTPException(404, tr("Printer not found"))
        return cam

    def public(pid, cam):
        out = cam.public(pid, svc.printer_settings(pid))
        hub = svc.hubs.get(pid)
        out["error"] = local(hub.error) if hub and hub.error else None
        out["viewers"] = len(hub.viewers) if hub else 0
        return out

    @r.get("")
    async def list_cameras():
        ids = [row["id"] for row in db.list_printers()]
        cams = await asyncio.gather(*(svc.camera(pid) for pid in ids))
        return {"dashboard": svc.prefs.get("dashboard"),
                "cameras": [public(pid, c) for pid, c in zip(ids, cams) if c is not None]}

    @r.put("")
    def put_prefs(body: PrefsIn):
        svc.prefs.update(body.model_dump(exclude_none=True))
        manager.broadcast({"type": "camera.update"})
        return {"dashboard": svc.prefs.get("dashboard")}

    @r.post("/test")
    async def test(body: TestIn):
        url = body.url.strip()
        if body.printer_id:
            from .service import unmask_url
            url = unmask_url(url, svc.printer_settings(body.printer_id).get("url", ""))
        try:
            src, kind = source_for_url(url)
        except ValueError as e:
            raise HTTPException(400, local(e.args[0] if e.args else ""))
        hub = CameraHub(lambda: src, idle_grace=15)
        try:
            frame = await hub.snapshot(timeout=12)
        except CameraError as e:
            return {"ok": False, "message": local(e)}
        finally:
            await hub.close()
        return {"ok": True, "kind": kind, "bytes": len(frame.data), "message": tr("The camera works.")}

    @r.get("/{pid}")
    async def get_camera(pid: int, refresh: bool = False):
        return public(pid, await cam_or_404(pid, refresh))

    @r.put("/{pid}")
    async def put_camera(pid: int, body: CameraIn):
        if not db.get_printer(pid):
            raise HTTPException(404, tr("Printer not found"))
        values = body.model_dump(exclude_none=True)
        if "rotate" in values and values["rotate"] not in (0, 90, 180, 270):
            raise HTTPException(400, tr("Rotation must be 0, 90, 180 or 270 degrees"))
        if values.get("mode") == "url" or (values.get("url") and svc.printer_settings(pid)["mode"] == "url"):
            url = values.get("url", svc.printer_settings(pid)["url"]).strip()
            if url:
                try:
                    source_for_url(url.replace("••••••", "x"))
                except ValueError as e:
                    raise HTTPException(400, local(e.args[0] if e.args else ""))
        svc.set_printer_settings(pid, values)
        manager.broadcast({"type": "camera.update", "printer_id": pid})
        return public(pid, await cam_or_404(pid, True))

    @r.get("/{pid}/snapshot")
    async def snapshot(pid: int):
        cam = await cam_or_404(pid)
        if not cam.available:
            raise HTTPException(409, local(cam.reason))
        try:
            frame = await svc.hub(pid, cam).snapshot()
        except CameraError as e:
            raise HTTPException(503, local(e.args[0] if e.args else ""))
        return Response(frame.data, media_type=frame.mime, headers=NO_CACHE)

    @r.get("/{pid}/stream")
    async def stream(pid: int, request: Request, frames: int = 0):
        """Live picture as multipart/x-mixed-replace (works in a plain <img>). frames=N stops after N frames."""
        cam = await cam_or_404(pid)
        if not cam.available:
            raise HTTPException(409, local(cam.reason))
        hub = svc.hub(pid, cam)
        try:  # fail with a readable error (the <img> gets onerror) instead of an empty stream
            await hub.snapshot(max_age=10, timeout=15)
        except CameraError as e:
            raise HTTPException(503, local(e.args[0] if e.args else ""))

        async def body():
            sent = 0
            gen = hub.stream()
            try:
                async for f in gen:
                    yield (f"--{BOUNDARY}\r\nContent-Type: {f.mime}\r\nContent-Length: {len(f.data)}\r\n\r\n"
                           .encode() + f.data + b"\r\n")
                    sent += 1
                    if frames and sent >= frames:
                        break
                    if await request.is_disconnected():
                        break
            except CameraError:
                pass  # the browser sees the stream end and shows "reconnecting"
            finally:
                with contextlib.suppress(Exception):
                    await gen.aclose()

        return StreamingResponse(body(), media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
                                 headers={**NO_CACHE, "X-Accel-Buffering": "no"})

    return r
