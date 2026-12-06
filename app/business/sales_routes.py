"""REST API for the price calculator, quotes and invoices: /api/business/price..., /api/business/docs..."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import sales_da  # noqa: F401 - registers the Danish texts
from .sales import LOGO_MAX, SalesService
from .service import BusinessError


SIMPLE = {"hourly_rate": 0, "setup_fee": 0, "min_price": 0, "vat_pct": 0, "round_to": 1, "finish_minutes_per_unit": 0}


class RatesIn(BaseModel):
    hourly_rate: float | None = Field(None, ge=0, le=100000)
    machine_per_hour: float | None = Field(None, ge=0, le=100000)
    setup_minutes_per_plate: float | None = Field(None, ge=0, le=1440)
    finish_minutes_per_unit: float | None = Field(None, ge=0, le=1440)
    failure_pct: float | None = Field(None, ge=0, le=500)
    markup_pct: float | None = Field(None, ge=0, le=10000)
    setup_fee: float | None = Field(None, ge=0, le=10_000_000)
    vat_pct: float | None = Field(None, ge=0, le=100)
    round_to: float | None = Field(None, ge=0, le=100000)
    min_price: float | None = Field(None, ge=0, le=10_000_000)
    kwh_price: float | None = Field(None, ge=0, le=1000)
    printer_watts: float | None = Field(None, ge=0, le=5000)


class CalcIn(BaseModel):
    qty: int = Field(1, ge=1, le=1_000_000)
    units_per_plate: int = Field(1, ge=1, le=10000)
    plate_minutes: float = Field(0, ge=0, le=100000)
    filament_g: float = Field(0, ge=0, le=1_000_000)
    price_per_kg: float | None = Field(None, ge=0, le=100000)
    extra_per_unit: float = Field(0, ge=0, le=1_000_000)
    finish_minutes_per_unit: float | None = Field(None, ge=0, le=1440)
    setup_fee: float | None = Field(None, ge=0, le=10_000_000)
    markup_pct: float | None = Field(None, ge=0, le=10000)
    private: bool = False
    simple: bool = False  # the hobby calculator: only filament, power, machine wear and a little extra; no VAT


class SalesSettingsIn(BaseModel):
    quote_prefix: str | None = Field(None, max_length=10)
    next_quote_number: int | None = Field(None, ge=1, le=10**9)
    invoice_prefix: str | None = Field(None, max_length=10)
    next_invoice_number: int | None = Field(None, ge=1, le=10**9)
    quote_valid_days: int | None = Field(None, ge=0, le=365)
    payment_days: int | None = Field(None, ge=0, le=365)
    vat_number: str | None = Field(None, max_length=40)
    bank_reg: str | None = Field(None, max_length=10)
    bank_account: str | None = Field(None, max_length=30)
    iban: str | None = Field(None, max_length=40)
    swift: str | None = Field(None, max_length=15)
    mobilepay: str | None = Field(None, max_length=30)
    website: str | None = Field(None, max_length=100)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    quote_terms: str | None = Field(None, max_length=3000)
    invoice_note: str | None = Field(None, max_length=3000)
    footer: str | None = Field(None, max_length=300)
    language: str | None = Field(None, pattern=r"^(|en|da)$")


class DocLineIn(BaseModel):
    description: str = Field("", max_length=1000)
    qty: float = Field(1, ge=0, le=10_000_000)
    unit: str = "pcs"
    unit_price: float = Field(0, ge=-10_000_000, le=10_000_000)
    cost: float | None = Field(None, ge=0, le=10_000_000)
    product_id: int | None = None
    file_id: int | None = None
    calc: dict | None = None


class DocIn(BaseModel):
    kind: str = "quote"
    title: str | None = Field(None, max_length=200)
    customer: str | None = Field(None, max_length=120)
    company: str | None = Field(None, max_length=120)
    vat_number: str | None = Field(None, max_length=40)
    address: str | None = Field(None, max_length=300)
    zip: str | None = Field(None, max_length=20)
    city: str | None = Field(None, max_length=80)
    country: str | None = Field(None, max_length=60)
    email: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)
    reference: str | None = Field(None, max_length=120)
    intro: str | None = Field(None, max_length=3000)
    note: str | None = Field(None, max_length=3000)
    internal_note: str | None = Field(None, max_length=3000)
    issue_date: str | None = None
    due_date: str | None = None
    vat_pct: float | None = Field(None, ge=0, le=100)
    private: bool | None = None
    discount_pct: float | None = Field(None, ge=0, le=100)
    lang: str | None = None
    lines: list[DocLineIn] | None = Field(None, max_length=500)


class DecideIn(BaseModel):
    accepted: bool
    make_order: bool = False
    make_invoice: bool = False


class PaidIn(BaseModel):
    paid: bool = True


def _errors(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except BusinessError as e:
            raise HTTPException(e.code, str(e))
    return wrapper


def create_router(app, business, data_dir) -> APIRouter:
    svc = SalesService(business, data_dir)
    app.state.sales = svc
    r = APIRouter(prefix="/api/business")

    # ---- calculator ------------------------------------------------
    @r.get("/price/rates")
    def rates():
        return {**svc.rates(), "materials": svc.materials()}

    @r.put("/price/rates")
    def put_rates(x: RatesIn):
        return {**svc.update_rates(x.model_dump(exclude_none=True)), "materials": svc.materials()}

    @r.get("/price/source")
    @_errors
    def source(product_id: int | None = None, file_id: int | None = None):
        return svc.source(product_id, file_id)

    @r.post("/price")
    @_errors
    def calculate(x: CalcIn):
        d = x.model_dump()
        simple = d.pop("simple")
        return svc.calculate(d, SIMPLE if simple else None)

    # ---- settings for documents ----------------------------------------
    @r.get("/sales/settings")
    def sales_settings():
        return svc.settings()

    @r.put("/sales/settings")
    @_errors
    def put_sales_settings(x: SalesSettingsIn):
        return svc.update_settings(x.model_dump(exclude_none=True))

    @r.get("/sales/overview")
    def sales_overview():
        return svc.overview()

    @r.get("/sales/customers")
    def customers(q: str = ""):
        return svc.customers(q)

    @r.get("/sales/logo")
    def logo():
        p = svc.logo_path()
        if not p:
            raise HTTPException(404)
        return FileResponse(p, headers={"Cache-Control": "no-cache"})

    @r.post("/sales/logo")
    @_errors
    def upload_logo(file: UploadFile = File(...)):
        return svc.set_logo(file.file.read(LOGO_MAX + 1))

    @r.delete("/sales/logo")
    def delete_logo():
        return svc.delete_logo()

    # ---- documents -------------------------------------------------
    @r.get("/docs")
    def docs(kind: str | None = None, status: str | None = None, q: str = ""):
        return svc.docs(kind, status, q)

    @r.post("/docs", status_code=201)
    @_errors
    def add_doc(x: DocIn):
        d = x.model_dump(exclude_none=True)
        lines = d.pop("lines", None)
        return svc.add_doc(d.pop("kind"), d, lines)

    @r.get("/docs/{did}")
    @_errors
    def doc(did: int):
        return svc.doc(did)

    @r.put("/docs/{did}")
    @_errors
    def update_doc(did: int, x: DocIn):
        d = x.model_dump(exclude_unset=True)
        d.pop("kind", None)
        lines = d.pop("lines", None)
        return svc.update_doc(did, d, lines)

    @r.delete("/docs/{did}", status_code=204)
    @_errors
    def delete_doc(did: int):
        svc.delete_doc(did)

    @r.get("/docs/{did}/pdf")
    @_errors
    def pdf(did: int, download: bool = False):
        data, name = svc.pdf(did)
        disp = "attachment" if download else "inline"
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": f"{disp}; filename*=UTF-8''{quote(name)}",
                                 "Cache-Control": "no-store"})

    @r.post("/docs/{did}/send")
    @_errors
    def send(did: int):
        return svc.mark_sent(did)

    @r.post("/docs/{did}/issue")
    @_errors
    def issue(did: int):
        return svc.issue(did)

    @r.post("/docs/{did}/decide")
    @_errors
    def decide(did: int, x: DecideIn):
        return svc.decide(did, x.accepted, x.make_order, x.make_invoice)

    @r.post("/docs/{did}/undo")
    @_errors
    def undo(did: int):
        return svc.undo_decision(did)

    @r.get("/docs/{did}/producible")
    @_errors
    def producible(did: int):
        ok, skipped = svc.order_lines(svc._get(did))
        return {"lines": [ln["description"] for ln in ok], "skipped": skipped}

    @r.post("/docs/{did}/invoice", status_code=201)
    @_errors
    def make_invoice(did: int):
        return svc.invoice_from(did)

    @r.post("/docs/{did}/paid")
    @_errors
    def paid(did: int, x: PaidIn):
        return svc.mark_paid(did, x.paid)

    @r.post("/docs/{did}/credit", status_code=201)
    @_errors
    def credit(did: int):
        return svc.credit(did)

    @r.post("/docs/{did}/duplicate", status_code=201)
    @_errors
    def duplicate(did: int):
        return svc.duplicate(did)

    @r.post("/orders/{oid}/invoice", status_code=201)
    @_errors
    def order_invoice(oid: int):
        return svc.invoice_from_order(oid)

    return r
