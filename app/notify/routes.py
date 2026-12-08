"""REST API for phone notifications: /api/notify/..."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import channels, webpush
from ..i18n import tr
from .service import EVENTS, NotifyService


class ChannelIn(BaseModel):
    kind: str
    name: str = Field("", max_length=60)
    config: dict = {}
    events: list[str] | None = None
    enabled: bool = True


class SettingsIn(BaseModel):
    quiet_enabled: bool | None = None
    quiet_start: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")
    quiet_end: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")
    app_url: str | None = Field(None, max_length=200)


def create_router(app, db, manager) -> APIRouter:
    svc = NotifyService(db, manager)
    app.state.notify = svc
    manager.events.subscribe(svc.on_event)
    # built-in kinds added later: register_event switches default-on kinds on for recipients that already exist
    svc.register_event("print_offline", urgent=True, default=True)
    svc.register_event("queue_item_held", urgent=False, default=True, tags=["pause_button"], render=lambda pid, d: (
        tr("Queue: file put on hold"),
        tr("{name} failed {n} times in a row and is on hold. Check the file and the printer, and release it in the queue.",
           name=d.get("name") or "?", n=d.get("failures") or "?")))
    svc.register_event("queue_empty", urgent=False, default=True, tags=["inbox_tray"], render=lambda pid, d: (
        tr("Queue is empty"),
        tr("{name} was the last job. Add more to the queue to keep the printers busy.", name=d.get("name") or "?")))
    r = APIRouter(prefix="/api/notify")

    def guard(fn, *a):
        try:
            return fn(*a)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.get("/info")
    def info():
        return {"kinds": channels.KINDS, "events": [{"key": k, "urgent": u, "default": d} for k, (u, d) in EVENTS.items()],
                "settings": svc.prefs.all(), "push_key": webpush.public_key(db)}

    @r.get("/push/key")
    def push_key():
        """The public key a browser needs to subscribe to messages from this Spoolmill (Web Push)."""
        return {"key": webpush.public_key(db)}

    @r.get("/channels")
    def list_channels():
        return svc.list_channels()

    @r.post("/channels", status_code=201)
    def add(c: ChannelIn):
        cid = guard(svc.add_channel, c.kind, c.name, c.config, c.events, c.enabled)
        return svc.get_channel(cid)

    @r.put("/channels/{cid}")
    def update(cid: int, c: ChannelIn):
        guard(svc.update_channel, cid, c.kind, c.name, c.config, c.events, c.enabled)
        return svc.get_channel(cid)

    @r.delete("/channels/{cid}", status_code=204)
    def delete(cid: int):
        svc.delete_channel(cid)

    @r.post("/channels/{cid}/test")
    async def test(cid: int):
        try:
            ok, err = await svc.test(cid)
        except LookupError as e:
            raise HTTPException(404, str(e))
        if not ok:
            raise HTTPException(502, err)
        return {"ok": True}

    @r.get("/log")
    def log(limit: int = 50):
        return svc.log(min(limit, 500))

    @r.get("/settings")
    def get_settings():
        return svc.prefs.all()

    @r.put("/settings")
    def put_settings(b: SettingsIn):
        svc.prefs.update(b.model_dump(exclude_none=True))
        return svc.prefs.all()

    return r
