"""/api/publiclink: open Spoolmill from anywhere (Tailscale Funnel or Cloudflare Tunnel), login required."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import tr
from . import da  # noqa: F401 - registers the Danish texts
from .service import PublicLink, PublicLinkError


class StartIn(BaseModel):
    provider: Literal["tailscale", "cloudflare"]
    mode: Literal["quick", "domain", "token"] = "quick"
    hostname: str = Field("", max_length=253)
    token: str = Field("", max_length=4000)


def create_router(app, db, manager, data_dir) -> APIRouter:
    def port() -> int:
        return int(getattr(app.state, "port", None) or 8080)

    def on_event(event, pid, data):
        manager.events.emit(event, pid, data)
        notify = getattr(app.state, "notify", None)
        if notify is not None and event == "public_link_changed":
            # notifications link to the app: follow the new address if they used the old one (or none)
            cur = (notify.prefs.get("app_url") or "").rstrip("/")
            if not cur or cur == (data.get("old") or "").rstrip("/"):
                notify.prefs.update({"app_url": data["url"]})

    def why_offline() -> str:
        pn = getattr(app.state, "printernet", None)
        if pn is not None and pn.needs_router_fix(pn.st):
            return ("The Pi sends its internet to the printers' router on the network cable, which has no internet. "
                    "Open Settings, Printer network and choose 'Use this setup', then press the button again.")
        return ""

    svc = PublicLink(db, data_dir, port, lambda: app.state.auth.enabled,
                     broadcast=manager.broadcast, emit=on_event, why_offline=why_offline)
    app.state.publiclink = svc

    notify = getattr(app.state, "notify", None)
    if notify is not None:
        def render(_pid, data):
            return (tr("Spoolmill has a new link"),
                    tr("The temporary Cloudflare link changed. Open Spoolmill here: {url}", url=data.get("url", "")))
        notify.register_event("public_link_changed", urgent=False, default=True, render=render, tags=["link"])

    @asynccontextmanager
    async def lifespan(_app):
        await svc.boot()
        yield
        await svc.close()

    r = APIRouter(prefix="/api/publiclink", lifespan=lifespan)

    def fail(e: PublicLinkError):
        raise HTTPException(409, tr(e.text, **e.params))

    @r.get("")
    def status():
        return svc.view(tr)

    @r.post("/start")
    async def start(body: StartIn):
        try:
            await svc.start(body.provider, mode=body.mode, hostname=body.hostname, token=body.token)
        except PublicLinkError as e:
            fail(e)
        return svc.view(tr)

    @r.post("/stop")
    async def stop():
        await svc.stop()
        return svc.view(tr)

    @r.post("/forget")
    async def forget():
        await svc.forget()
        return svc.view(tr)

    return r
