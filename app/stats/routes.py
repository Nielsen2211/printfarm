"""REST API for print statistics: /api/stats/..."""
from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import tr
from .service import REASONS, StatsService


class NoteIn(BaseModel):
    reason: str | None = None
    note: str | None = Field(None, max_length=1000)


def create_router(app, db, manager) -> APIRouter:
    svc = StatsService(db, manager, app.state.filament.prefs)
    app.state.stats = svc
    manager.events.subscribe(svc.on_event)
    r = APIRouter(prefix="/api/stats")

    @r.get("/summary")
    def summary(days: int = 30):
        return svc.summary(days)

    @r.get("/jobs")
    def jobs(days: int = 30, printer_id: int | None = None, outcome: str | None = None, limit: int = 200,
             q: str = "", before: float | None = None):
        """days=0 means all prints (the History page)."""
        since = 0 if days <= 0 else time.time() - min(days, 3650) * 86400
        return svc.jobs(since, printer_id, outcome, min(limit, 2000), q[:200], before)

    @r.get("/jobs/{job_id}")
    def job(job_id: int):
        j = svc.job(job_id)
        if not j:
            raise HTTPException(404, tr("Print not found"))
        return j

    @r.get("/reasons")
    def reasons():
        return list(REASONS)

    @r.put("/jobs/{job_id}/note")
    def note(job_id: int, b: NoteIn):
        try:
            svc.set_note(job_id, b.reason, b.note)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    return r
