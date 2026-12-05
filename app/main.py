"""Web server: REST API, live WebSocket and the dashboard files."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .adapters import ADAPTERS
from .db import Database
from .filament import routes as filament_routes
from .notify import routes as notify_routes
from .stats import routes as stats_routes
from .manager import MASK, PrinterManager
from .models import AdapterError

STATIC = Path(__file__).parent / "static"


class PrinterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str
    group: str = ""
    position: int = 0
    model: str = ""
    enabled: bool = True
    config: dict = {}


class DemoIn(BaseModel):
    racks: int = Field(2, ge=1, le=10)
    per_rack: int = Field(6, ge=1, le=20)


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^\w.\- ]", "_", name).strip() or "print"
    return name[:120]


def create_app(data_dir: str | Path | None = None) -> FastAPI:
    data_dir = Path(data_dir or os.environ.get("PRINTFARM_DATA", "data"))
    db = Database(data_dir / "printfarm.db")
    manager = PrinterManager(db)

    @asynccontextmanager
    async def lifespan(app):
        await manager.start()
        yield
        await manager.stop()

    app = FastAPI(title="PrintFarm", version=__version__, lifespan=lifespan)
    app.state.db = db
    app.state.manager = manager

    def fail(e: Exception, code=409):
        raise HTTPException(code, str(e))

    def check_kind(kind: str):
        if kind not in ADAPTERS:
            raise HTTPException(400, f"Ukendt printertype: {kind}")

    # ---- printers --------------------------------------------------
    @app.get("/api/printers")
    def list_printers():
        return manager.all_views()

    @app.get("/api/printer-types")
    def printer_types():
        return [{"kind": k, "accepts": list(a.accepts), "secret_keys": list(a.secret_keys)} for k, a in ADAPTERS.items()]

    @app.post("/api/printers", status_code=201)
    async def add_printer(p: PrinterIn):
        check_kind(p.kind)
        pid = db.add_printer(p.name.strip(), p.kind, p.group.strip(), p.position, p.model.strip(), p.config)
        if not p.enabled:
            db.update_printer(pid, enabled=0)
        await manager.reload(pid)
        manager.events.emit("printer_added", pid)
        return manager.printer_view(pid)

    @app.put("/api/printers/{pid}")
    async def update_printer(pid: int, p: PrinterIn):
        row = db.get_printer(pid)
        if not row:
            raise HTTPException(404, "Printeren findes ikke")
        check_kind(p.kind)
        config = dict(p.config)
        for k, v in config.items():
            if v == MASK:  # secret left unchanged in the form
                config[k] = row["config"].get(k, "")
        db.update_printer(pid, name=p.name.strip(), kind=p.kind, group_name=p.group.strip(), position=p.position,
                          model=p.model.strip(), enabled=int(p.enabled), config=config)
        await manager.reload(pid)
        return manager.printer_view(pid)

    @app.delete("/api/printers/{pid}", status_code=204)
    async def delete_printer(pid: int):
        db.delete_printer(pid)
        await manager.reload(pid)
        manager.events.emit("printer_removed", pid)

    @app.post("/api/printers/{pid}/print")
    async def start_print(pid: int, file: UploadFile = File(...), options: str = Form("{}")):
        try:
            opts = json.loads(options or "{}")
        except ValueError:
            raise HTTPException(400, "Ugyldige indstillinger")
        name = safe_filename(file.filename or "print.gcode")
        tmpdir = Path(tempfile.mkdtemp(dir=data_dir))
        try:
            path = tmpdir / name
            with open(path, "wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, file.file, fh)
            await manager.start_print(pid, path, name, opts)
        except AdapterError as e:
            fail(e)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return manager.printer_view(pid)

    @app.post("/api/printers/{pid}/{action}")
    async def printer_action(pid: int, action: str):
        try:
            if action == "clear-plate":
                await manager.clear_plate(pid)
            elif action in ("pause", "resume", "cancel"):
                await manager.command(pid, action)
            else:
                raise HTTPException(404, "Ukendt handling")
        except AdapterError as e:
            fail(e)
        manager._dirty.add(pid)
        return manager.printer_view(pid)

    @app.get("/api/history")
    def history(limit: int = 100, printer_id: int | None = None):
        return db.history(min(limit, 1000), printer_id)

    @app.post("/api/demo", status_code=201)
    async def demo(d: DemoIn):
        """Add a set of simulated printers so the dashboard can be tried without hardware."""
        import random
        states = ["printing"] * 6 + ["finished", "idle", "paused", "error", "failed"]
        jobs = ["Plantepind", "Kabelholder", "Krog 4-pak", "Vægbeslag", "Telefonholder", "Lampeskærm"]
        models = ["P1S", "X1C", "A1", "H2S"]
        ids = []
        for r in range(1, d.racks + 1):
            model = models[(r - 1) % len(models)]
            for i in range(1, d.per_rack + 1):
                cfg = {"speed": 60, "initial": random.choice(states), "job_name": random.choice(jobs),
                       "duration_s": random.randint(1, 6) * 3600}
                pid = db.add_printer(f"R{r}-{i:02d}", "simulator", f"R{r}", i, model, cfg)
                if cfg["initial"] in ("finished", "failed"):
                    db.update_printer(pid, plate_clear_pending=1)
                await manager.reload(pid)
                ids.append(pid)
        return {"added": len(ids)}

    @app.get("/api/info")
    def info():
        return {"version": __version__, "printer_types": list(ADAPTERS)}

    # ---- feature modules -------------------------------------------
    app.include_router(filament_routes.create_router(app, db, manager))
    app.include_router(stats_routes.create_router(app, db, manager))
    app.include_router(notify_routes.create_router(app, db, manager))

    # ---- live updates ----------------------------------------------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        q = manager.listen()
        try:
            await sock.send_json({"type": "snapshot", "printers": manager.all_views()})
            while True:
                msg = await q.get()
                await sock.send_json(msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            manager.unlisten(q)

    # ---- dashboard -------------------------------------------------
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app
