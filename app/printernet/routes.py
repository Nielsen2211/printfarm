"""/api/printernet: give the printers their own Wi-Fi from this computer, while it stays on the normal network by cable."""
from __future__ import annotations

import os
import platform
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth.remote import lan_addresses
from ..i18n import tr
from . import da  # noqa: F401 - registers the Danish texts
from .service import TEXTS, INSTALL_CMD, PrinterNet, PrinterNetError


class OnIn(BaseModel):
    ssid: str = Field("", max_length=32)
    password: str = Field("", max_length=63)
    country: str = Field("", max_length=2)
    channel: int = 0
    internet: bool = False


class InternetIn(BaseModel):
    internet: bool


class RouterIn(BaseModel):
    on: bool


def create_router(app, db, manager) -> APIRouter:
    svc = PrinterNet(db, manager, app.state.discovery, broadcast=manager.broadcast,
                     install_kind=os.environ.get("SPOOLMILL_INSTALL", ""), system=platform.system())
    app.state.printernet = svc

    @asynccontextmanager
    async def lifespan(_app):
        await svc.boot()
        yield
        await svc.close()

    r = APIRouter(prefix="/api/printernet", lifespan=lifespan)

    def via(request: Request) -> str:
        server = request.scope.get("server") or ("", 0)
        return server[0] or ""

    def lan_url(request: Request) -> str:
        port = (request.scope.get("server") or ("", 80))[1]
        eth = ((svc.st or {}).get("ethernet") or {}).get("addresses") or []
        ip = eth[0].split("/")[0] if eth else next(iter(lan_addresses()), "")
        return f"http://{ip}" + ("" if port in (80, None) else f":{port}") if ip else ""

    def view(request: Request):
        return svc.view(tr, via(request), lan_url(request))

    def fail(e: PrinterNetError):
        text = TEXTS.get(e.code, TEXTS["failed"])
        raise HTTPException(409, tr(text, **{"cmd": INSTALL_CMD, "detail": "", "url": "", **e.params}))

    @r.get("")
    async def status(request: Request):
        await svc.status()
        return view(request)

    @r.post("/on")
    async def turn_on(body: OnIn, request: Request):
        try:
            await svc.turn_on(body.model_dump(), via(request))
        except PrinterNetError as e:
            if e.code == "via_wifi":
                e.params["url"] = lan_url(request)
            fail(e)
        return view(request)

    @r.post("/confirm")
    async def confirm(request: Request):
        svc.confirm()
        return view(request)

    @r.post("/off")
    async def turn_off(request: Request):
        try:
            await svc.turn_off()
        except PrinterNetError as e:
            fail(e)
        return view(request)

    @r.put("/internet")
    async def internet(body: InternetIn, request: Request):
        try:
            await svc.set_internet(body.internet)
        except PrinterNetError as e:
            fail(e)
        return view(request)

    @r.post("/router")
    async def router(body: RouterIn, request: Request):
        """Printers on their own router behind the cable: the Pi keeps its internet on the Wi-Fi."""
        try:
            await (svc.router_on() if body.on else svc.router_off())
        except PrinterNetError as e:
            fail(e)
        return view(request)

    @r.post("/dismiss")
    async def dismiss(request: Request):
        svc.dismiss()
        return view(request)

    @r.post("/refresh")
    async def refresh(request: Request):
        await svc.status(force=True)
        if svc.subnet():
            await svc.tick()
        elif svc.router_active() and svc.discovery:
            await svc._scan()
        return view(request)

    return r
