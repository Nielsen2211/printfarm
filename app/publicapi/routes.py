"""The open local API (/api/v1) and the API key management used by the app (/api/apikeys).

/api/v1 is the stable, documented API for other programs: a webshop or a script can add orders and print
jobs, a spreadsheet can read printer status. Every call needs an API key (see keys.py); the AuthGuard in
auth/routes.py checks it. Keys are "read" (look only) or "write" (also add jobs/orders and control printers).
Documentation: docs/api.md, the API page in the app, and the OpenAPI file /api/v1/openapi.json.
"""
from __future__ import annotations

import asyncio
import csv
import io
import shutil
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.openapi.utils import get_openapi
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .. import __version__
from ..i18n import tr
from ..models import AdapterError
from .keys import ApiKeys

V1 = "/api/v1"
OPENAPI_PATH = f"{V1}/openapi.json"


# ---------------------------------------------------------------- request bodies
class KeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scope: str = "read"


class KeyPatch(BaseModel):
    name: str | None = Field(None, max_length=60)
    scope: str | None = None


class QueueIn(BaseModel):
    file_id: int = Field(description="A file in the library (GET /api/v1/files)")
    copies: int = Field(1, ge=1, le=10000)
    priority: int = Field(0, description="2 urgent, 1 high, 0 normal, -1 low")
    printer_id: int | None = Field(None, description="Only print on this printer")
    plate: int = Field(1, ge=1, description="Plate of a multi-plate 3MF")
    note: str = Field("", max_length=500)
    reference: str | None = Field(None, max_length=80, description="Your own reference, e.g. a webshop order number")


class OrderLineIn(BaseModel):
    sku: str | None = Field(None, description="Product SKU (or use product_id or name)")
    product_id: int | None = None
    name: str | None = Field(None, description="Product name, when there is no SKU")
    qty: int = Field(ge=1, le=1_000_000)
    unit_price: float | None = Field(None, ge=0)


class OrderIn(BaseModel):
    number: str | None = Field(None, max_length=40, description="Your order number. Sending the same number again returns the existing order (safe to retry).")
    channel: str | None = Field("API", max_length=40, description="Where the order came from, e.g. Webshop or Etsy")
    customer: str | None = Field(None, max_length=120)
    company: str | None = Field(None, max_length=120)
    address: str | None = Field(None, max_length=300)
    zip: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=80)
    country: str | None = Field(None, max_length=60)
    email: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=2000)
    due_date: str | None = Field(None, description="YYYY-MM-DD")
    lines: list[OrderLineIn] = Field(min_length=1)
    produce: bool = Field(False, description="Also send what is missing from stock to the print queue")


# ---------------------------------------------------------------- helpers
def require_write(request: Request):
    key = (request.scope.get("state") or {}).get("api_key") or {}
    if key.get("scope") != "write":
        raise HTTPException(403, tr("This API key can only read. Make a key with \"Read and change\" to add jobs or control printers."))


def as_csv(rows: list[dict], columns: list[str]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in columns])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8")


def iso(ts: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts)) if ts else None


def printer_out(v: dict) -> dict:
    s = v["state"]
    active = s["status"] in ("printing", "paused", "preparing")
    return {
        "id": v["id"], "name": v["name"], "placement": v["group"], "model": v["model"], "type": v["kind"],
        "enabled": v["enabled"], "status": v["display_status"], "needs": v["needs"],
        "can_start": v["can_start"], "hold_reason": v.get("hold_reason"),
        "job": s["job_name"] if active or v["display_status"] in ("finished", "failed") else None,
        "progress": s["progress"], "remaining_s": s["remaining_s"] if active else None,
        "finishes_at": iso(time.time() + s["remaining_s"]) if active and s["remaining_s"] else None,
        "layer": s["layer"], "total_layers": s["total_layers"],
        "nozzle_temp": s["nozzle_temp"], "bed_temp": s["bed_temp"], "chamber_temp": s["chamber_temp"],
        "error": s["error"], "updated_at": iso(s["updated_at"]),
    }


PRINTER_COLS = ["id", "name", "placement", "model", "status", "needs", "job", "progress", "remaining_s", "finishes_at",
                "nozzle_temp", "bed_temp", "error"]


def queue_out(it: dict) -> dict:
    return {
        "id": it["id"], "file_id": it["file_id"], "name": it["name"], "copies": it["copies"], "done": it["done"],
        "failed": it["failed"], "printing": it["printing"], "remaining": it["remaining"], "priority": it["priority"],
        "printer_id": it["printer_id"], "held": it["held"], "status": it["status"], "reference": it.get("tag") or None,
        "note": it["note"], "est_time_s": it["est_time_s"], "filament_g": it["filament_g"],
        "eta": it.get("eta"), "created_at": iso(it["created_at"]), "finished_at": iso(it["finished_at"]),
    }


QUEUE_COLS = ["id", "name", "copies", "done", "printing", "remaining", "priority", "status", "reference", "created_at"]


def file_out(f: dict) -> dict:
    return {"id": f["id"], "name": f["name"], "filename": f["filename"], "folder": f["folder"], "size": f["size"],
            "est_time_s": f["est_time_s"], "filament_g": f["filament_g"], "filament_type": f["filament_type"],
            "printer_model": f["printer_model"], "plates": len(f["plates"]) or 1, "print_count": f["print_count"],
            "created_at": iso(f["created_at"])}


# ---------------------------------------------------------------- key management (logged-in app users)
def create_keys_router(keys: ApiKeys) -> APIRouter:
    r = APIRouter(prefix="/api/apikeys")

    @r.get("")
    def list_keys():
        return keys.list()

    @r.post("", status_code=201)
    def create_key(body: KeyIn):
        try:
            return keys.create(body.name, body.scope)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.patch("/{kid}")
    def patch_key(kid: int, body: KeyPatch):
        try:
            return keys.update(kid, body.name, body.scope)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.delete("/{kid}", status_code=204)
    def delete_key(kid: int):
        if not keys.delete(kid):
            raise HTTPException(404, tr("API key not found"))

    return r


# ---------------------------------------------------------------- /api/v1
def create_v1_router(app, db, manager, data_dir: Path) -> APIRouter:
    r = APIRouter(prefix=V1, tags=["Spoolmill API v1"])
    write = [Depends(require_write)]

    def queue():
        q = getattr(app.state, "queue", None)
        if q is None:
            raise HTTPException(404, tr("The print queue is not available"))
        return q

    def business():
        b = getattr(app.state, "business", None)
        if b is None or not b.enabled:
            raise HTTPException(404, tr("The business module is off. Turn it on under Settings → Features."))
        return b

    def _tag(reference: str | None) -> str | None:
        return f"api:{reference.strip()}" if reference and reference.strip() else None

    def _out(it: dict) -> dict:
        o = queue_out(it)
        if o["reference"] and o["reference"].startswith("api:"):
            o["reference"] = o["reference"][4:]
        return o

    def get_printer(pid: int) -> dict:
        v = manager.printer_view(pid)
        if not v:
            raise HTTPException(404, tr("Printer not found"))
        return v

    @r.get("", summary="Check the key and see the farm")
    def root(request: Request):
        key = (request.scope.get("state") or {}).get("api_key") or {}
        views = manager.all_views()
        counts: dict[str, int] = {}
        for v in views:
            counts[v["display_status"]] = counts.get(v["display_status"], 0) + 1
        return {"api": 1, "version": __version__, "farm": app.state.settings.get("farm_name") or "Spoolmill",
                "key": {"name": key.get("name"), "scope": key.get("scope")},
                "printers": len(views), "by_status": counts,
                "need_attention": sum(1 for v in views if v["needs"]),
                "queued_jobs": len([i for i in app.state.queue.items("active") if i["status"] == "queued"])
                if getattr(app.state, "queue", None) else None}

    # ---- printers --------------------------------------------------
    @r.get("/printers", summary="All printers with live status")
    def printers(format: str = Query("json", pattern="^(json|csv)$")):
        rows = [printer_out(v) for v in manager.all_views()]
        return as_csv(rows, PRINTER_COLS) if format == "csv" else rows

    @r.get("/printers/{pid}", summary="One printer")
    def printer(pid: int):
        return printer_out(get_printer(pid))

    @r.post("/printers/{pid}/{action}", dependencies=write,
            summary="pause, resume, cancel or clear-plate (the plate is empty, the next job may start)")
    async def printer_action(pid: int, action: str):
        get_printer(pid)
        try:
            if action == "clear-plate":
                await manager.clear_plate(pid)
            elif action in ("pause", "resume", "cancel"):
                await manager.command(pid, action)
            else:
                raise HTTPException(404, tr("Unknown action"))
        except AdapterError as e:
            raise HTTPException(409, str(e))
        manager.touch(pid)
        return printer_out(get_printer(pid))

    # ---- print history -------------------------------------------------
    @r.get("/jobs", summary="Finished and running prints, newest first")
    def jobs(limit: int = Query(100, ge=1, le=5000), printer_id: int | None = None,
             since: float | None = Query(None, description="Unix time; only prints started after it"),
             format: str = Query("json", pattern="^(json|csv)$")):
        where, params = ["1=1"], []
        if printer_id is not None:
            where.append("j.printer_id = ?")
            params.append(printer_id)
        if since is not None:
            where.append("j.started_at >= ?")
            params.append(since)
        rows = db.query("SELECT j.id, j.printer_id, p.name AS printer, j.name, j.started_at, j.ended_at, j.outcome"
                        " FROM print_jobs j JOIN printers p ON p.id = j.printer_id"
                        f" WHERE {' AND '.join(where)} ORDER BY j.started_at DESC LIMIT ?", (*params, limit))
        out = [{**j, "started_at": iso(j["started_at"]), "ended_at": iso(j["ended_at"]),
                "duration_s": round(j["ended_at"] - j["started_at"]) if j["ended_at"] else None,
                "outcome": j["outcome"] or "running"} for j in rows]
        return as_csv(out, ["id", "printer", "name", "started_at", "ended_at", "duration_s", "outcome"]) if format == "csv" else out

    # ---- files ------------------------------------------------------
    @r.get("/files", summary="Print files in the library")
    def files(q: str = ""):
        lib = getattr(app.state, "library", None)
        return [file_out(f) for f in lib.list(q)] if lib else []

    @r.post("/files", status_code=201, dependencies=write,
            summary="Upload a print file (.3mf, .gcode, .bgcode); optionally queue copies right away")
    async def upload(file: UploadFile = File(...), folder: str = Form(""),
                     copies: int = Form(0, ge=0, le=10000, description="Copies to queue now (0 = only upload)"),
                     reference: str | None = Form(None, max_length=80)):
        lib = getattr(app.state, "library", None)
        if lib is None:
            raise HTTPException(404, tr("The print queue is not available"))
        tmpdir = Path(tempfile.mkdtemp(dir=lib.root))
        try:
            tmp = tmpdir / "upload"
            with open(tmp, "wb") as fh:
                await asyncio.to_thread(shutil.copyfileobj, file.file, fh)
            try:
                f = await asyncio.to_thread(lib.add, tmp, file.filename or "print.gcode", folder)
            except ValueError as e:
                raise HTTPException(400, str(e))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        out = file_out(f)
        if copies:
            iid = queue().add_item(f["id"], copies, tag=_tag(reference))
            out["queued"] = _out(queue().item(iid))
        return out

    # ---- queue ------------------------------------------------------
    @r.get("/queue", summary="Print jobs waiting or printing (status=active), done, or all")
    def list_queue(status: str = Query("active", pattern="^(active|done|all)$"),
                   reference: str | None = None, format: str = Query("json", pattern="^(json|csv)$")):
        items = [_out(i) for i in queue().items(status, _tag(reference), with_eta=status == "active")]
        return as_csv(items, QUEUE_COLS) if format == "csv" else items

    @r.post("/queue", status_code=201, dependencies=write, summary="Add a print job to the queue")
    def add_to_queue(body: QueueIn):
        try:
            iid = queue().add_item(body.file_id, body.copies, body.priority, _tag(body.reference), body.printer_id,
                                   None, body.note, body.plate)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _out(queue().item(iid))

    @r.get("/queue/{iid}", summary="One queue job")
    def queue_item(iid: int):
        it = queue().item(iid)
        if not it:
            raise HTTPException(404, tr("Not found"))
        return _out(it)

    @r.delete("/queue/{iid}", status_code=204, dependencies=write,
              summary="Remove a job from the queue (copies already printing finish)")
    def remove_from_queue(iid: int):
        if not queue().remove_item(iid):
            raise HTTPException(404, tr("Not found"))

    # ---- business: products and orders ------------------------------------
    @r.get("/products", summary="Products with stock (business module)")
    def products():
        return business().products()

    @r.get("/orders", summary="Orders (business module); status: active, open, packed, shipped, waiting, ready")
    def orders(status: str | None = None, format: str = Query("json", pattern="^(json|csv)$")):
        rows = business().orders(status)
        if format == "csv":
            return as_csv(rows, ["id", "number", "channel", "customer", "state", "units", "missing_units", "total",
                                 "due_date", "tracking"])
        return rows

    def find_order(ref: str) -> dict:
        b = business()
        row = db.one("SELECT id FROM business_orders WHERE number = ?", (ref,))
        if not row and ref.isdigit():
            row = db.one("SELECT id FROM business_orders WHERE id = ?", (int(ref),))
        if not row:
            raise HTTPException(404, tr("Order not found"))
        return b.order(row["id"])

    @r.get("/orders/{ref}", summary="One order, by your order number or our id")
    def order(ref: str):
        return find_order(ref)

    @r.post("/orders", status_code=201, dependencies=write,
            summary="Create an order. Lines name products by SKU, product_id or name. Same number twice = no duplicate.")
    def add_order(body: OrderIn, response: Response):
        from ..business.service import BusinessError
        b = business()
        if body.number and db.one("SELECT 1 FROM business_orders WHERE number = ?", (body.number.strip(),)):
            response.status_code = 200
            return find_order(body.number.strip()) | {"created": False}
        lines = []
        for ln in body.lines:
            pid = ln.product_id
            if pid is None and ln.sku:
                row = db.one("SELECT id FROM business_products WHERE sku = ? AND archived = 0", (ln.sku.strip(),))
                pid = row["id"] if row else None
                if pid is None:
                    raise HTTPException(400, tr("No product has SKU {sku}", sku=ln.sku))
            if pid is None and ln.name:
                row = db.one("SELECT id FROM business_products WHERE lower(name) = lower(?) AND archived = 0", (ln.name.strip(),))
                pid = row["id"] if row else None
                if pid is None:
                    raise HTTPException(400, tr("No product is called {name}", name=ln.name))
            if pid is None:
                raise HTTPException(400, tr("Each line needs a sku, product_id or name"))
            lines.append({"product_id": pid, "qty": ln.qty, "unit_price": ln.unit_price})
        fields = body.model_dump(exclude={"lines", "produce"})
        try:
            o = b.add_order(lines, **fields)
            if body.produce:
                b.produce_for_order(o["id"], send_to_queue=True)
                o = b.order(o["id"])
        except BusinessError as e:
            raise HTTPException(e.code, str(e))
        return o | {"created": True}

    return r


def mount_openapi(app, v1: APIRouter):
    """A separate, public OpenAPI description of /api/v1 only (the app's internal API is not part of it)."""
    cache: dict = {}

    @app.get(OPENAPI_PATH, include_in_schema=False)
    def openapi():
        if "doc" not in cache:
            doc = get_openapi(title="Spoolmill API", version="1", routes=v1.routes,
                              description="Local API of Spoolmill. Send your key as `Authorization: Bearer pf_...`. "
                                          "See docs/api.md or the API page in the app.")
            doc.setdefault("components", {})["securitySchemes"] = {
                "apiKey": {"type": "http", "scheme": "bearer", "description": "An API key from Settings → API"}}
            doc["security"] = [{"apiKey": []}]
            cache["doc"] = doc
        return cache["doc"]
