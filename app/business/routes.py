"""REST API for the business module: /api/business/..."""
from __future__ import annotations

from datetime import date
from functools import wraps

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field

from dataclasses import replace

from ..settings import MODULES, Module, register_module
from .capacity import Capacity
from .service import BusinessError, BusinessService
from ..i18n import tr

# The module is pre-declared in app/settings.py; mark it as available now that it exists.
register_module(replace(MODULES["business"], ready=True) if "business" in MODULES else Module(
    "business", "Business", "Products, production runs, stock, orders and shipping.",
    ("business", "farm"), ready=True, order=40, icon="box"))


class SettingsIn(BaseModel):
    enabled: bool | None = None
    currency: str | None = Field(None, max_length=8)
    filament_price_per_kg: float | None = Field(None, ge=0)
    next_order_number: int | None = Field(None, ge=1)
    order_prefix: str | None = Field(None, max_length=10)
    sender: dict | None = None
    capacity_printers: list[int] | None = None


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    sku: str = Field("", max_length=40)
    file_id: int | None = None
    file_match: str = Field("", max_length=200)
    units_per_plate: int = Field(1, ge=1, le=10000)
    plate_minutes: float = Field(0, ge=0)
    filament_g: float = Field(0, ge=0)
    price: float = Field(0, ge=0)
    unit_cost: float | None = Field(None, ge=0)
    weight_g: float = Field(0, ge=0)
    length_mm: float = Field(0, ge=0)
    width_mm: float = Field(0, ge=0)
    height_mm: float = Field(0, ge=0)
    min_stock: int = Field(0, ge=0)
    notes: str = Field("", max_length=2000)
    archived: bool = False


class RunIn(BaseModel):
    product_id: int
    target: int = Field(ge=1, le=1_000_000)
    printers: int = Field(1, ge=1, le=1000)
    due_date: str | None = None
    note: str = Field("", max_length=500)
    status: str = "active"
    order_id: int | None = None
    send_to_queue: bool = False


class RunPatch(BaseModel):
    target: int | None = Field(None, ge=1, le=1_000_000)
    printers: int | None = Field(None, ge=1, le=1000)
    due_date: str | None = None
    note: str | None = Field(None, max_length=500)
    status: str | None = None


class RegisterIn(BaseModel):
    good: int = Field(0, ge=-100000, le=100000)
    scrap: int = Field(0, ge=-100000, le=100000)
    plates_ok: int = Field(0, ge=-10000, le=10000)
    plates_failed: int = Field(0, ge=-10000, le=10000)
    note: str = Field("", max_length=200)


class AdjustIn(BaseModel):
    qty: int | None = None
    set_to: int | None = None
    note: str = Field("", max_length=200)


class LineIn(BaseModel):
    product_id: int
    qty: int = Field(ge=0, le=1_000_000)
    unit_price: float | None = Field(None, ge=0)


class OrderIn(BaseModel):
    number: str | None = Field(None, max_length=40)
    channel: str | None = Field(None, max_length=40)
    customer: str | None = Field(None, max_length=120)
    company: str | None = Field(None, max_length=120)
    address: str | None = Field(None, max_length=300)
    zip: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=80)
    country: str | None = Field(None, max_length=60)
    email: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)
    note: str | None = Field(None, max_length=2000)
    due_date: str | None = None
    carrier: str | None = Field(None, max_length=60)
    tracking: str | None = Field(None, max_length=80)
    lines: list[LineIn] | None = None


class BoxIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    length_mm: float = Field(gt=0)
    width_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)
    max_weight_g: float = Field(20000, gt=0)
    box_weight_g: float = Field(0, ge=0)
    cost: float = Field(0, ge=0)
    stock: int | None = Field(None, ge=0)
    archived: bool = False


class PackIn(BaseModel):
    packages: list[dict] | None = None
    force: bool = False


class ShipIn(BaseModel):
    carrier: str = Field("", max_length=60)
    tracking: str = Field("", max_length=80)


class PlanIn(BaseModel):
    lines: list[LineIn]


class QueueIn(BaseModel):
    priority: int = Field(0, ge=-1, le=2)


class ProduceIn(BaseModel):
    send_to_queue: bool = False


def _errors(fn):
    """Turn BusinessError into an HTTP error with the Danish message."""
    @wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except BusinessError as e:
            raise HTTPException(e.code, str(e))
    return wrapper


def register(app: FastAPI, db, manager) -> BusinessService:
    svc = BusinessService(db, manager)
    svc.app_state = app.state
    app.state.business = svc
    r = APIRouter(prefix="/api/business")

    # ---- settings / overview ---------------------------------------
    @r.get("/settings")
    def get_settings():
        return svc.settings()

    @r.put("/settings")
    @_errors
    def put_settings(s: SettingsIn):
        return svc.update_settings(s.model_dump(exclude_none=True))

    @r.get("/overview")
    def overview():
        return svc.overview()

    # ---- products --------------------------------------------------
    @r.get("/products")
    def products(archived: bool = False):
        return svc.products(archived)

    @r.post("/products", status_code=201)
    @_errors
    def add_product(p: ProductIn):
        return svc.add_product(**p.model_dump())

    @r.get("/products/{pid}")
    @_errors
    def product(pid: int):
        out = svc.product(pid)
        out["boxes"] = svc.box_capacity(pid)
        return out

    @r.put("/products/{pid}")
    @_errors
    def update_product(pid: int, p: ProductIn):
        return svc.update_product(pid, **p.model_dump())

    @r.delete("/products/{pid}", status_code=204)
    @_errors
    def delete_product(pid: int):
        svc.delete_product(pid)

    @r.post("/products/{pid}/stock")
    @_errors
    def adjust(pid: int, a: AdjustIn):
        if a.qty is None and a.set_to is None:
            raise BusinessError(tr("Enter a quantity"), 400)
        return svc.adjust_stock(pid, a.qty, a.set_to, a.note)

    @r.get("/stock/moves")
    def moves(product_id: int | None = None, limit: int = 200):
        return svc.moves(product_id, min(limit, 2000))

    # ---- runs ------------------------------------------------------
    @r.get("/runs")
    def runs(status: str | None = None, product_id: int | None = None):
        return svc.runs(status, product_id)

    @r.post("/runs", status_code=201)
    @_errors
    def add_run(x: RunIn):
        return svc.add_run(**x.model_dump())

    @r.get("/runs/{rid}")
    @_errors
    def run(rid: int):
        return svc.run(rid)

    @r.patch("/runs/{rid}")
    @_errors
    def patch_run(rid: int, x: RunPatch):
        return svc.update_run(rid, **x.model_dump(exclude_unset=True))

    @r.delete("/runs/{rid}", status_code=204)
    @_errors
    def delete_run(rid: int):
        svc.delete_run(rid)

    @r.post("/runs/{rid}/register")
    @_errors
    def register_units(rid: int, x: RegisterIn):
        return svc.register(rid, **x.model_dump())

    @r.post("/runs/{rid}/queue")
    @_errors
    def queue_run(rid: int, x: QueueIn):
        return svc.send_run_to_queue(rid, x.priority)

    # ---- orders ----------------------------------------------------
    @r.get("/orders")
    def orders(status: str | None = None):
        return svc.orders(status)

    @r.post("/orders", status_code=201)
    @_errors
    def add_order(o: OrderIn):
        d = o.model_dump()
        lines = [ln for ln in (d.pop("lines") or [])]
        return svc.add_order(lines, **d)

    @r.get("/orders/{oid}")
    @_errors
    def order(oid: int):
        return svc.order(oid)

    @r.put("/orders/{oid}")
    @_errors
    def update_order(oid: int, o: OrderIn):
        d = o.model_dump(exclude_unset=True)
        lines = d.pop("lines", None)
        return svc.update_order(oid, lines, **d)

    @r.delete("/orders/{oid}", status_code=204)
    @_errors
    def delete_order(oid: int):
        svc.delete_order(oid)

    @r.post("/orders/{oid}/produce")
    @_errors
    def produce(oid: int, x: ProduceIn | None = None):
        return svc.produce_for_order(oid, bool(x and x.send_to_queue))

    @r.get("/orders/{oid}/boxes")
    @_errors
    def order_boxes(oid: int):
        return svc.order_box_plan(oid)

    @r.post("/orders/{oid}/pack")
    @_errors
    def pack(oid: int, x: PackIn | None = None):
        x = x or PackIn()
        return svc.pack(oid, x.packages, x.force)

    @r.post("/orders/{oid}/unpack")
    @_errors
    def unpack(oid: int):
        return svc.unpack(oid)

    @r.post("/orders/{oid}/ship")
    @_errors
    def ship(oid: int, x: ShipIn):
        return svc.ship(oid, x.carrier, x.tracking)

    @r.post("/orders/{oid}/cancel")
    @_errors
    def cancel(oid: int):
        return svc.cancel_order(oid)

    @r.post("/orders/{oid}/reopen")
    @_errors
    def reopen(oid: int):
        return svc.reopen_order(oid)

    # ---- boxes -----------------------------------------------------
    @r.get("/boxes")
    def boxes(archived: bool = False):
        return svc.boxes(archived)

    @r.post("/boxes", status_code=201)
    @_errors
    def add_box(b: BoxIn):
        return svc.add_box(**b.model_dump())

    @r.put("/boxes/{bid}")
    @_errors
    def update_box(bid: int, b: BoxIn):
        return svc.update_box(bid, **b.model_dump())

    @r.delete("/boxes/{bid}", status_code=204)
    @_errors
    def delete_box(bid: int):
        svc.delete_box(bid)

    # ---- capacity calendar (capacity.py) ----------------------------
    @r.get("/capacity")
    def capacity(days: int = 14):
        return Capacity(svc).calendar(max(1, min(days, 90)))

    @r.get("/capacity/ask")
    @_errors
    def capacity_ask(product_id: int, qty: int, by: str | None = None):
        if qty < 1 or qty > 1_000_000:
            raise BusinessError(tr("Quantity must be at least 1"), 400)
        if by:
            try:
                date.fromisoformat(by)
            except ValueError:
                raise BusinessError(tr("Invalid date"), 400)
        return Capacity(svc).ask(product_id, qty, by or None)

    @r.post("/boxes/plan")
    @_errors
    def plan(x: PlanIn):
        return svc.box_plan([ln.model_dump() for ln in x.lines])

    app.include_router(r)
    # price calculator, quotes and invoices (sales.py)
    from pathlib import Path

    from .sales_routes import create_router as sales_router
    app.include_router(sales_router(app, svc, None if db.path == ":memory:" else Path(db.path).parent))
    return svc
