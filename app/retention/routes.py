"""/api/retention: how long data is kept, what a clean-up would delete, and running it now."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..i18n import tr
from .service import RetentionService


class RetentionIn(BaseModel):
    history_days: int | None = None
    files_days: int | None = None
    queue_days: int | None = None
    notify_days: int | None = None


def create_router(app, db, manager, data_dir: Path) -> APIRouter:
    svc = RetentionService(app, db, manager, data_dir)
    app.state.retention = svc

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(prefix="/api/retention", lifespan=lifespan)

    def view() -> dict:
        p = svc.prefs.all()
        return {"settings": svc.settings(), "would_delete": svc.plan(), "usage": svc.usage(),
                "last_run": p["last_run"] or None, "last_result": p["last_result"] or None}

    @r.get("")
    def get():
        return view()

    @r.put("")
    def put(body: RetentionIn):
        try:
            svc.update(body.model_dump())
        except ValueError:
            raise HTTPException(400, tr("Pick one of the choices in the list"))
        return view()

    @r.post("/preview")
    def preview(body: RetentionIn):
        s = svc.settings() | {k: v for k, v in body.model_dump().items() if v is not None}
        return svc.plan(settings=s)

    @r.post("/run")
    async def run():
        result = await asyncio.to_thread(svc.run)
        return view() | {"result": result}

    return r
