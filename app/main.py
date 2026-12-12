"""Web server: REST API, live WebSocket and the dashboard files."""
from __future__ import annotations

import asyncio
import json
import logging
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
from .auth import routes as auth_routes
from .publiclink import routes as publiclink_routes
from .auth.tls import HttpsRedirect, Tls
from .auth.tls import create_router as tls_routes
from .business.routes import register as register_business
from .camera import routes as camera_routes
from .printerpics import routes as picture_routes
from .publicapi import routes as api_routes
from .retention import routes as retention_routes
from .publicapi.keys import ApiKeys
from .db import Database
from .adapters.octoprint import OctoPrintAuthorizer
from . import discovery as discovery_mod
from .discovery import DiscoveryCache, needs_for
from .adapters.bambu_errors import OfficialCatalog, set_catalog
from .adapters.bambu_errors import explain as explain_bambu
from .i18n import reset_language, set_default_language, tr, use_language
from .settings import PROFILES, Settings
from .filament import routes as filament_routes
from .filament import spoolman_api
from .notify import routes as notify_routes
from .mailer import routes as mail_routes
from .maintenance import routes as maintenance_routes
from .firmware import routes as firmware_routes
from .slicer import routes as slicer_routes
from .inhouse import routes as inhouse_routes
from .localname import routes as localname_routes
from .brand import routes as brand_routes
from .gettingstarted import routes as gettingstarted_routes
from .osupdate import routes as osupdate_routes
from .printernet import routes as printernet_routes
from .auth.local import LocalAdmin
from .wifi import routes as wifi_routes
from .plateswap import routes as plateswap_routes
from .stats import routes as stats_routes
from .scan import routes as scan_routes
from .manager import MASK, PrinterManager
from .models import AdapterError
from .queue import create_router as create_queue_router
from .system import routes as system_routes
from .offsite import routes as offsite_routes
from .findmodels import routes as findmodels_routes
from .gridfinity import routes as gridfinity_routes
from .generators import routes as generator_routes
from .system.backup import apply_pending_restore

STATIC = Path(__file__).parent / "static"


class PrinterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str
    group: str = ""
    position: int = 0
    model: str = ""
    enabled: bool = True
    config: dict = {}


class TestIn(BaseModel):
    kind: str
    config: dict = {}
    printer_id: int | None = None  # when editing: fill masked secrets from the stored printer


class SetupIn(BaseModel):
    profile: str
    farm_name: str = ""
    printer_count: int = Field(1, ge=1, le=1000)
    modules: dict[str, bool] = {}
    done: bool = True


class HostIn(BaseModel):
    host: str = Field(min_length=1, max_length=200)


class DemoIn(BaseModel):
    count: int = Field(6, ge=1, le=60)


class FreshStaticFiles(StaticFiles):
    """App files (CSS, JS, pictures) are checked with the server on every load ("no-cache" + ETag, so an unchanged
    file is a short 304). Without it a browser keeps an old style.css or page script for hours after an update."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers.setdefault("Cache-Control", "no-cache")
        return resp


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^\w.\- ]", "_", name).strip() or "print"
    return name[:120]


log = logging.getLogger(__name__)

class LanguageMiddleware:
    """Use the browser's language (X-Lang header, or ?lang= for links) for texts made in this request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        lang = dict(scope.get("headers") or []).get(b"x-lang", b"").decode() or None
        if not lang:
            for part in scope.get("query_string", b"").decode().split("&"):
                if part.startswith("lang="):
                    lang = part[5:]
        token = use_language(lang)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_language(token)


def create_app(data_dir: str | Path | None = None) -> FastAPI:
    # absolute, so paths stored or passed on (OpenSCAD/OrcaSlicer run with another working folder) still work
    data_dir = Path(data_dir or os.environ.get("SPOOLMILL_DATA", "data")).resolve()
    apply_pending_restore(data_dir)  # a backup chosen in the app is put in place before the database opens
    db = Database(data_dir / "printfarm.db")
    manager = PrinterManager(db)
    settings = Settings(db)

    discovery = DiscoveryCache()
    bambu_catalog = OfficialCatalog(data_dir / "bambu_codes_en.json")
    set_catalog(bambu_catalog)
    octo_auth = OctoPrintAuthorizer()

    @asynccontextmanager
    async def lifespan(app):
        await manager.start()
        app.state.notify.loop = asyncio.get_running_loop()  # so thread-pool API handlers can send messages too
        mdns = asyncio.create_task(app.state.localname.start())  # spoolmill.local; in the background, never blocks
        bg = None
        if not os.environ.get("SPOOLMILL_NO_DISCOVERY"):
            async def first_scan():
                await asyncio.sleep(3)
                try:
                    await discovery.refresh(force=True)
                except Exception:  # noqa: BLE001 - discovery is best effort
                    pass
            bg = asyncio.create_task(first_scan())

            async def fetch_bambu_texts():
                # Bambu's own sentence per error code, as an extra line under ours. Weekly, only with Bambu printers.
                await asyncio.sleep(20)
                if bambu_catalog.stale() and any(r["kind"] == "bambu" for r in db.list_printers()):
                    try:
                        await bambu_catalog.refresh()
                    except Exception as e:  # noqa: BLE001 - optional, offline is fine
                        log.info("could not fetch Bambu's error texts: %s", e)
            asyncio.create_task(fetch_bambu_texts())
        yield
        if bg:
            bg.cancel()
        mdns.cancel()
        await app.state.localname.stop()
        await app.state.camera.close()
        await manager.stop()

    app = FastAPI(title="Spoolmill", version=__version__, lifespan=lifespan)
    # Login guard first, so the language middleware (added after = runs before it) applies to its messages.
    app.include_router(auth_routes.create_router(app, db))
    app.state.api_keys = ApiKeys(db)
    app.state.local_admin = LocalAdmin(data_dir)
    app.add_middleware(auth_routes.AuthGuard, auth=app.state.auth, api_keys=app.state.api_keys, local=app.state.local_admin,
                       public_hosts=lambda: app.state.publiclink.hosts() if hasattr(app.state, "publiclink") else ())
    app.add_middleware(LanguageMiddleware)
    app.state.tls = Tls(db, data_dir)
    app.add_middleware(HttpsRedirect, tls=app.state.tls)  # outermost: plain-http browsers go to https first
    app.include_router(tls_routes(app, app.state.tls))
    set_default_language(settings.get("language"))
    app.state.db = db
    app.state.manager = manager
    app.state.settings = settings
    app.state.discovery = discovery
    register_business(app, db, manager)
    app.include_router(create_queue_router(app, data_dir))

    def fail(e: Exception, code=409):
        raise HTTPException(code, str(e))

    def check_kind(kind: str):
        if kind not in ADAPTERS:
            raise HTTPException(400, tr("Unknown printer type: {kind}", kind=kind))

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
            raise HTTPException(404, tr("Printer not found"))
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
            raise HTTPException(400, tr("Invalid settings"))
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
            elif action in ("did-finish", "did-not-finish"):
                manager.confirm_finished(pid, action == "did-finish")
            elif action in ("pause", "resume", "cancel"):
                await manager.command(pid, action)
            else:
                raise HTTPException(404, tr("Unknown action"))
        except AdapterError as e:
            fail(e)
        manager._dirty.add(pid)
        return manager.printer_view(pid)

    @app.get("/api/history")
    def history(limit: int = 100, printer_id: int | None = None):
        return db.history(min(limit, 1000), printer_id)

    @app.post("/api/demo", status_code=201)
    async def demo(d: DemoIn):
        """Add simulated printers so everything can be tried without hardware."""
        import random
        states = ["printing"] * 5 + ["finished", "idle", "paused", "failed"]
        jobs = [tr(j) for j in ("Plant stake", "Cable holder", "Hook 4-pack", "Wall bracket", "Phone stand", "Lamp shade")] + ["Benchy"]
        models = ["P1S", "X1C", "A1", "H2S"]
        places = [tr(p) for p in ("Workshop", "Garage", "Basement", "Office")]
        seen: dict[str, int] = {}
        for i in range(d.count):
            model = models[(i * len(models)) // d.count] if d.count > 3 else models[i % len(models)]
            seen[model] = seen.get(model, 0) + 1
            place = places[i // 8] if d.count > 4 else ""
            initial = random.choice(states) if d.count > 2 else ["printing", "finished"][i % 2]
            cfg = {"speed": 60, "initial": initial, "job_name": random.choice(jobs),
                   "duration_s": random.randint(1, 6) * 3600}
            pid = db.add_printer(tr("{model} no. {n}", model=model, n=seen[model]) if d.count > 1 else model,
                                 "simulator", place, i, model, cfg)
            if initial in ("finished", "failed"):
                db.update_printer(pid, plate_clear_pending=1)
            await manager.reload(pid)
        return {"added": d.count}

    @app.delete("/api/demo", status_code=204)
    async def remove_demo():
        for r in db.list_printers():
            if r["kind"] == "simulator":
                db.delete_printer(r["id"])
                await manager.reload(r["id"])

    @app.post("/api/printers/test")
    async def test_printer(body: TestIn):
        check_kind(body.kind)
        config = dict(body.config)
        if body.printer_id:
            row = db.get_printer(body.printer_id)
            for k, v in config.items():
                if v == MASK and row:
                    config[k] = row["config"].get(k, "")
        return await manager.test_connection(body.kind, config)

    def mark_known(items: list[dict]) -> list[dict]:
        rows = db.list_printers()
        hosts = {(r["config"].get("host") or "").split(":")[0].lower() for r in rows}
        serials = {(r["config"].get("serial") or "").upper() for r in rows} - {""}
        out = []
        for f in items:
            f = {k: v for k, v in f.items() if k != "seen_at"}
            f["known"] = f["host"].split(":")[0].lower() in hosts or (f.get("serial") or "").upper() in serials
            f["needs"] = needs_for(f)
            out.append(f)
        order = {"bambu": 0, "prusalink": 1, "elegoo": 2, "creality": 3, "anycubic": 4, "moonraker": 5, "octoprint": 6}
        return sorted(out, key=lambda f: (f["known"], order.get(f["kind"], 9), f.get("name") or f["host"]))

    @app.get("/api/discover")
    async def discover_printers():
        """Scan the network now (takes ~4 s)."""
        return mark_known(await discovery.refresh(force=True))

    @app.get("/api/discovered")
    async def discovered(refresh: bool = False):
        """Printers seen on the network that are not added yet (from the last scan; refresh=1 rescans if stale)."""
        items = await discovery.refresh() if refresh else list(discovery.items.values())
        return [f for f in mark_known(items) if not f["known"]]

    @app.post("/api/printers/identify")
    async def identify_printer(body: HostIn):
        found = await discovery_mod.identify(body.host)
        if not found:
            raise HTTPException(404, tr("We found no printer at that address. Check that it's on and on the same network."))
        return mark_known([found])[0]

    @app.post("/api/octoprint/authorize")
    async def octoprint_authorize(body: HostIn):
        try:
            return await octo_auth.start(body.host)
        except AdapterError as e:
            fail(e)

    @app.get("/api/octoprint/authorize/{sid}")
    def octoprint_authorize_status(sid: str):
        st = octo_auth.status(sid)
        if not st:
            raise HTTPException(404, tr("Unknown approval"))
        return st

    # ---- Bambu error codes ------------------------------------------
    @app.get("/api/bambu/explain/{code}")
    def bambu_explain(code: str, model: str | None = None):
        """Plain explanation of a Bambu HMS or error code, e.g. 0700_2000_0002_0001 or 0300_400C."""
        try:
            return explain_bambu(code, model)
        except ValueError:
            raise HTTPException(400, tr("That doesn't look like a Bambu error code. It looks like 0700_2000_0002_0001 or 0300_400C."))

    # ---- settings, modules and the setup wizard --------------------
    @app.get("/api/settings")
    def get_settings():
        return settings.all()

    @app.put("/api/settings")
    def put_settings(values: dict):
        settings.update(values)
        if "language" in values:
            set_default_language(values["language"])
        manager.broadcast({"type": "settings", "settings": settings.all()})
        return settings.all()

    @app.get("/api/modules")
    def modules():
        return settings.modules()

    @app.post("/api/setup")
    def setup(body: SetupIn):
        if body.profile not in PROFILES:
            raise HTTPException(400, tr("Unknown profile"))
        settings.update({"profile": body.profile, "farm_name": body.farm_name.strip(),
                         "printer_count": body.printer_count, "setup.done": body.done})
        settings.update({f"modules.{k}": bool(v) for k, v in body.modules.items()})
        manager.broadcast({"type": "settings", "settings": settings.all()})
        return settings.all()

    @app.get("/api/info")
    def info():
        return {"version": __version__, "printer_types": list(ADAPTERS)}

    # ---- feature modules -------------------------------------------
    app.include_router(filament_routes.create_router(app, db, manager, data_dir))
    # tools made for Spoolman (Klipper/Moonraker, OctoPrint, Home Assistant) use our spools: key in the address or header
    app.include_router(spoolman_api.create_router(app, app.state.filament, "/spoolman/{api_key}/api/v1", with_ws=True),
                       include_in_schema=False)
    app.include_router(spoolman_api.create_router(app, app.state.filament, "/api/v1", with_ws=False), include_in_schema=False)
    app.include_router(scan_routes.create_router(app))  # after filament: QR pages for printers and places
    app.include_router(stats_routes.create_router(app, db, manager))
    app.include_router(notify_routes.create_router(app, db, manager))
    app.include_router(system_routes.create_router(app, data_dir))
    app.include_router(offsite_routes.create_router(app))
    app.include_router(findmodels_routes.create_router(app))   # after the queue: it fills the library
    app.include_router(gridfinity_routes.create_router(app, data_dir))   # after the queue too
    app.include_router(generator_routes.create_router(app, data_dir))    # shares OpenSCAD with Gridfinity
    app.include_router(retention_routes.create_router(app, db, manager, data_dir))  # before modules that add keepers
    app.include_router(maintenance_routes.create_router(app, db, manager))
    app.include_router(plateswap_routes.create_router(app, db, manager))
    app.include_router(camera_routes.create_router(app, db, manager))
    app.include_router(inhouse_routes.create_router(app, db, manager, data_dir))
    app.include_router(mail_routes.create_router(app, db, manager, data_dir))
    app.include_router(picture_routes.create_router(app, db, manager, data_dir))
    app.include_router(publiclink_routes.create_router(app, db, manager, data_dir))
    app.include_router(localname_routes.create_router(app, db))
    app.include_router(brand_routes.create_router(app, data_dir))
    app.include_router(printernet_routes.create_router(app, db, manager))
    app.include_router(osupdate_routes.create_router(app, db, manager, data_dir))
    app.include_router(wifi_routes.create_router(app))
    app.include_router(gettingstarted_routes.create_router(app, db, manager))
    app.include_router(firmware_routes.create_router(app, db, manager, data_dir))
    app.include_router(slicer_routes.create_router(app, db, manager, data_dir))
    app.include_router(api_routes.create_keys_router(app.state.api_keys))
    v1 = api_routes.create_v1_router(app, db, manager, data_dir)
    app.include_router(v1)
    api_routes.mount_openapi(app, v1)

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
    app.mount("/static", FreshStaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    # Installable phone app (PWA): manifest and service worker must live at the root.
    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(STATIC / "pwa" / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(STATIC / "pwa" / "sw.js", media_type="text/javascript",
                            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    return app
