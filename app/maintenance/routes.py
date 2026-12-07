"""REST API for maintenance: /api/maintenance/..."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..i18n import tr
from ..settings import Module, register_module
from . import da  # noqa: F401  (Danish texts)
from . import presets
from .service import MaintenanceService

register_module(Module("maintenance", "Maintenance", "Reminders to clean, oil and check your printers after a number of print hours, prints or days.",
                       ("hobby", "business", "farm", "inhouse"), ready=True, order=25, icon="wrench"))


class TaskIn(BaseModel):
    name: str = Field("", max_length=120)
    how: str = Field("", max_length=1000)
    preset: str | None = None
    every_hours: float | None = Field(None, ge=0, le=100000)
    every_jobs: int | None = Field(None, ge=0, le=100000)
    every_days: int | None = Field(None, ge=0, le=3650)
    last_done_days_ago: float | None = Field(None, ge=0, le=3650)


class DoneIn(BaseModel):
    note: str = Field("", max_length=1000)


class ModeIn(BaseModel):
    on: bool
    note: str = Field("", max_length=300)
    done_task_ids: list[int] = []


class PrinterIn(BaseModel):
    hours_offset: float = Field(0, ge=0, le=1000000)


class SettingsIn(BaseModel):
    block_overdue: bool | None = None
    auto_add: bool | None = None


def create_router(app, db, manager) -> APIRouter:
    svc = MaintenanceService(db, manager)
    app.state.maintenance = svc
    retention = getattr(app.state, "retention", None)
    if retention is not None:  # keep every print since a task was last done, so the counters stay right
        retention.add_job_keeper(svc.oldest_needed)
    notify = getattr(app.state, "notify", None)
    if notify is not None:
        def render(pid, data):
            p = db.get_printer(pid)
            name = p["name"] if p else "Spoolmill"
            return (tr("{name}: maintenance due", name=name),
                    tr("Time to: {task}. Mark it as done in Spoolmill when you have done it.", task=tr(data.get("name") or "")))
        notify.register_event("maintenance_due", urgent=False, default=True, render=render, tags=["wrench"])

    @asynccontextmanager
    async def lifespan(_app):
        await svc.start()
        yield
        await svc.stop()

    r = APIRouter(prefix="/api/maintenance", lifespan=lifespan)

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def printer_or_404(pid: int):
        if not db.get_printer(pid):
            raise HTTPException(404, tr("Printer not found"))

    @r.get("/overview")
    def overview():
        return svc.overview()

    @r.get("/printers/{pid}")
    def printer(pid: int):
        printer_or_404(pid)
        return {**svc.summary(pid), "task_list": svc.tasks(pid), "log": svc.log(pid, 20)}

    @r.put("/printers/{pid}")
    def put_printer(pid: int, b: PrinterIn):
        printer_or_404(pid)
        svc.set_hours_offset(pid, b.hours_offset)
        return svc.summary(pid)

    @r.get("/printers/{pid}/presets")
    def printer_presets(pid: int):
        p = db.get_printer(pid)
        if not p:
            raise HTTPException(404, tr("Printer not found"))
        have = {t["preset"] for t in svc.tasks(pid)}
        fam = presets.family(p["kind"], p["model"])
        rec = presets.recommended(p["kind"], p["model"])
        rec_keys = {t["preset"] for t in rec}
        others = [presets.task(k) for k in presets.TASKS if k not in rec_keys]
        return {"family": presets.FAMILIES[fam]["label"],
                "recommended": [{**t, "added": t["preset"] in have} for t in rec],
                "other": [{**t, "added": t["preset"] in have} for t in others]}

    @r.post("/printers/{pid}/presets")
    def add_presets(pid: int):
        printer_or_404(pid)
        return {"added": svc.seed(pid, force=True)}

    @r.post("/printers/{pid}/tasks", status_code=201)
    def add_task(pid: int, b: TaskIn):
        tid = guard(svc.add_task, pid, b.model_dump(exclude={"last_done_days_ago"}), b.last_done_days_ago)
        return next(t for t in svc.tasks(pid) if t["id"] == tid)

    @r.put("/tasks/{tid}")
    def put_task(tid: int, b: TaskIn):
        guard(svc.update_task, tid, b.model_dump(exclude={"last_done_days_ago", "preset"}), b.last_done_days_ago)
        t = db.one("SELECT * FROM maint_tasks WHERE id = ?", (tid,))
        return svc.task_view(t)

    @r.delete("/tasks/{tid}", status_code=204)
    def delete_task(tid: int):
        guard(svc.delete_task, tid)

    @r.post("/tasks/{tid}/done")
    def done(tid: int, b: DoneIn):
        return guard(svc.done, tid, b.note)

    @r.post("/printers/{pid}/mode")
    def mode(pid: int, b: ModeIn):
        guard(svc.set_mode, pid, b.on, b.note, b.done_task_ids)
        return svc.summary(pid)

    @r.get("/log")
    def log(printer_id: int | None = None, limit: int = 100):
        return svc.log(printer_id, max(1, min(limit, 1000)))

    @r.get("/settings")
    def get_settings():
        return svc.prefs.all()

    @r.put("/settings")
    def put_settings(b: SettingsIn):
        svc.prefs.update(b.model_dump(exclude_none=True))
        svc.changed()
        if b.auto_add:
            svc.seed_all()
        return svc.prefs.all()

    return r
