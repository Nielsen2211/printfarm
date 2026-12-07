"""REST API for e-mail: /api/mail/... (print room) and /api/inhouse/portal/mail (a colleague's own choice)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..i18n import tr
from . import da  # noqa: F401 - Danish texts
from .service import MailService
from .transport import PRESETS, MailError


class SettingsIn(BaseModel):
    method: str | None = Field(None, max_length=10)
    preset: str | None = Field(None, max_length=30)
    host: str | None = Field(None, max_length=200)
    port: int | None = None
    security: str | None = Field(None, max_length=10)
    username: str | None = Field(None, max_length=200)
    password: str | None = Field(None, max_length=500)
    tenant: str | None = Field(None, max_length=200)
    client_id: str | None = Field(None, max_length=100)
    client_secret: str | None = Field(None, max_length=500)
    from_addr: str | None = Field(None, max_length=200)
    from_name: str | None = Field(None, max_length=100)
    colleagues: bool | None = None
    colleague_events: list[str] | None = None
    daily_cap: int | None = None


class TestIn(BaseModel):
    to: str = Field(max_length=200)


class ColleagueIn(BaseModel):
    on: bool | None = None
    email: str | None = Field(None, max_length=200)


def create_router(app, db, manager, data_dir) -> APIRouter:
    svc = MailService(db, manager, data_dir, app.state)
    app.state.mail = svc
    notify = getattr(app.state, "notify", None)
    if notify is not None:
        notify.add_handler("email", svc)
        notify.register_event("filament_reorder", urgent=False, default=True, render=svc.render_reorder,
                              tags=["shopping_cart"])

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(lifespan=lifespan)

    @r.get("/api/mail/settings")
    def get_settings():
        return {**svc.settings_view(), "presets": PRESETS}

    @r.put("/api/mail/settings")
    def put_settings(b: SettingsIn):
        try:
            return {**svc.update_settings(b.model_dump(exclude_none=True)), "presets": PRESETS}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.post("/api/mail/test")
    async def test(b: TestIn):
        try:
            await svc.test(b.to)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except MailError as e:
            raise HTTPException(502, str(e))
        return {"ok": True}

    @r.get("/api/mail/outbox")
    def outbox():
        """What is waiting to be sent (bundles and daily summaries), per recipient."""
        return svc.pending()

    @r.post("/api/mail/flush")
    async def flush():
        """Send everything that is waiting now (also daily summaries)."""
        rows = svc.pending()
        if rows:
            db.execute("UPDATE mail_outbox SET send_after = 0 WHERE sent_at IS NULL")
        return {"sent": await svc.flush()}

    # ---- a colleague on the request page: "e-mail me about my requests"
    def colleague(request: Request) -> dict:
        inhouse = getattr(app.state, "inhouse", None)
        if not inhouse or not inhouse.portal_on:
            raise HTTPException(404, tr("Not found"))
        person = inhouse.session_person(request.cookies.get("pf_request"))
        if not person:
            raise HTTPException(401, tr("Log in again"))
        return person

    @r.get("/api/inhouse/portal/mail")
    def get_colleague(request: Request):
        return svc.colleague_view(colleague(request))

    @r.put("/api/inhouse/portal/mail")
    def put_colleague(b: ColleagueIn, request: Request):
        person = colleague(request)
        try:
            svc.set_colleague(person, b.on, b.email)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return svc.colleague_view(db.one("SELECT * FROM inhouse_people WHERE id = ?", (person["id"],)))

    return r
