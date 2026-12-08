"""Off-site backup: /api/offsite/..."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel

from . import da  # noqa: F401 - registers the Danish texts
from .service import OffsiteService
from .targets import TargetError


class SettingsIn(BaseModel):
    kind: str
    config: dict = {}
    enabled: bool | None = None
    keep: int | None = None


class TestIn(BaseModel):
    kind: str
    config: dict = {}


def create_router(app: FastAPI) -> APIRouter:
    svc = OffsiteService(app, app.state.system)
    app.state.offsite = svc

    def fail(e: Exception):
        raise HTTPException(400, str(e))

    @asynccontextmanager
    async def lifespan(_app):
        task = None if os.environ.get("SPOOLMILL_NO_SYSTEM_LOOP") else asyncio.create_task(svc.loop_forever())
        yield
        if task:
            task.cancel()

    r = APIRouter(prefix="/api/offsite", lifespan=lifespan)

    @r.get("")
    def overview():
        return svc.overview()

    @r.put("")
    async def save(body: SettingsIn):
        try:
            if body.enabled:
                # check before it is switched on, so a typo shows now and not tonight
                await asyncio.to_thread(svc.target(body.kind, svc.merged(body.kind, body.config)).test)
            svc.save(body.kind, body.config, body.enabled, body.keep)
        except TargetError as e:
            fail(e)
        svc.system.push(backups=True)
        return svc.overview()

    @r.post("/off")
    def turn_off():
        svc.prefs.update({"enabled": False, "last_error": "", "last_error_at": 0, "pending": ""})
        svc.system.push(backups=True)
        return svc.overview()

    @r.post("/test")
    async def test(body: TestIn):
        try:
            await asyncio.to_thread(svc.target(body.kind, svc.merged(body.kind, body.config)).test)
        except TargetError as e:
            fail(e)
        return {"ok": True}

    @r.post("/send")
    async def send_now():
        try:
            return await asyncio.to_thread(svc.send_newest)
        except TargetError as e:
            fail(e)

    @r.get("/backups")
    async def remote_backups():
        try:
            return await asyncio.to_thread(svc.remote_list)
        except TargetError as e:
            fail(e)

    @r.post("/backups/{name}/fetch", status_code=201)
    async def fetch(name: str):
        try:
            entry = await asyncio.to_thread(svc.fetch, name)
        except TargetError as e:
            fail(e)
        svc.system.push(backups=True)
        return entry

    return r
