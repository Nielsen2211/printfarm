"""Price calculator, quotes, invoices and credit notes for the business module.

Not an accounting system: it makes the documents you send to a customer and keeps track of whether a quote
was accepted and an invoice paid. Bookkeeping and VAT returns still happen in the owner's accounting program.

- Quote: draft -> sent -> accepted | declined. Gets its number when created (gaps don't matter for quotes).
  Accepting can make an order (production + shipping) and an invoice.
- Invoice: draft -> sent (issued: gets the next invoice number and is locked) -> paid. Drafts can be deleted;
  an issued invoice can only be cancelled with a credit note, so the numbers have no gaps.
- Credit note: a copy of an invoice that cancels it, numbered in the invoice series.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time
from pathlib import Path

from ..i18n import current_language, tr
from ..prefs import Prefs
from . import pricing
from .service import BusinessError, BusinessService

log = logging.getLogger(__name__)

KINDS = ("quote", "invoice", "credit")
UNITS = ("pcs", "hours", "none")

SALES_DEFAULTS = {
    "quote_prefix": "",
    "next_quote_number": 1001,
    "invoice_prefix": "",
    "next_invoice_number": 1001,
    "quote_valid_days": 30,
    "payment_days": 8,
    "vat_number": "",       # the owner's CVR / VAT number
    "bank_reg": "",
    "bank_account": "",
    "iban": "",
    "swift": "",
    "mobilepay": "",
    "website": "",
    "color": "#5146e5",
    "logo": "",             # file name in <data>/business/, empty = none
    "quote_terms": "",      # default text under a quote
    "invoice_note": "",     # default text under an invoice
    "footer": "",
    "language": "",         # PDF language for new documents; empty = the language of the browser that made it
}

DOC_FIELDS = ("title", "customer", "company", "vat_number", "address", "zip", "city", "country", "email", "phone",
              "reference", "intro", "note", "internal_note", "issue_date", "due_date", "vat_pct", "private",
              "discount_pct", "lang")
CUSTOMER_FIELDS = ("customer", "company", "vat_number", "address", "zip", "city", "country", "email", "phone")
LOCKED_OK = ("internal_note",)  # what can still change on an issued invoice / decided quote

LOGO_MAX = 3 * 1024 * 1024


def _now() -> float:
    return time.time()


def _today() -> dt.date:
    return dt.date.today()


def _date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(str(s)[:10]).isoformat()
    except ValueError:
        raise BusinessError(tr("Invalid date"), 400) from None


class SalesService:
    def __init__(self, business: BusinessService, data_dir: Path | None = None):
        self.biz = business
        self.db = business.db
        self.dir = Path(data_dir) / "business" if data_dir else None
        self.prefs = Prefs(self.db, "sales", SALES_DEFAULTS)
        self.rate_prefs = Prefs(self.db, "pricing", pricing.DEFAULT_RATES)
        # electricity price and printer power are shared with the filament module and statistics
        self.cost_prefs = Prefs(self.db, "filament", {"kwh_price": 2.5, "printer_watts": 120,
                                                      "default_price_per_kg": 180.0})
        self._logo_cache: tuple[float, object] | None = None

    # ---- settings ----------------------------------------------------
    def rates(self) -> dict:
        r = self.rate_prefs.all()
        r["kwh_price"] = self.cost_prefs.get("kwh_price")
        r["printer_watts"] = self.cost_prefs.get("printer_watts")
        r["price_per_kg"] = self.default_price_per_kg()
        r["currency"] = self.biz.settings()["currency"]
        return r

    def update_rates(self, changes: dict) -> dict:
        for k in ("kwh_price", "printer_watts"):
            if changes.get(k) is not None:
                self.cost_prefs.update({k: float(changes[k])})
        self.rate_prefs.update({k: float(v) for k, v in changes.items() if k in pricing.DEFAULT_RATES and v is not None})
        return self.rates()

    def default_price_per_kg(self) -> float:
        stored = self.db.one("SELECT value FROM settings WHERE key = 'filament.default_price_per_kg'")
        if stored:
            return float(json.loads(stored["value"]) or 0)
        return float(self.biz.settings().get("filament_price_per_kg") or 180)

    def materials(self) -> list[dict]:
        """Average price per kg of each filament type in stock (from the filament module), most used first."""
        try:
            rows = self.db.query(
                "SELECT material, COUNT(*) AS n, AVG(price * 1000.0 / net_weight_g) AS per_kg FROM filament_spools "
                "WHERE price > 0 AND net_weight_g > 0 AND material != '' GROUP BY UPPER(material) ORDER BY n DESC")
        except Exception:  # noqa: BLE001 - filament tables missing
            return []
        return [{"material": r["material"], "price_per_kg": round(r["per_kg"], 2), "spools": r["n"]} for r in rows]

    def settings(self) -> dict:
        s = self.prefs.all()
        s["has_logo"] = bool(s["logo"] and self.dir and (self.dir / s["logo"]).exists())
        s["sender"] = self.biz.settings()["sender"]
        s["currency"] = self.biz.settings()["currency"]
        return s

    def update_settings(self, changes: dict) -> dict:
        changes = {k: v for k, v in changes.items() if k in SALES_DEFAULTS and k != "logo" and v is not None}
        for k in ("next_quote_number", "next_invoice_number"):
            if k in changes and int(changes[k]) < 1:
                raise BusinessError(tr("The number must be at least 1"), 400)
        self.prefs.update(changes)
        return self.settings()

    # ---- logo --------------------------------------------------------
    def set_logo(self, raw: bytes) -> dict:
        from . import pdf
        if not self.dir:
            raise BusinessError(tr("There is nowhere to save the logo"), 500)
        if len(raw) > LOGO_MAX:
            raise BusinessError(tr("The logo is too big. Use a picture under 3 MB."), 400)
        raw = _normalize_logo(raw)
        try:
            pdf.load_image(raw)
        except Exception:  # noqa: BLE001
            raise BusinessError(tr("Use a PNG or JPG picture for the logo."), 400) from None
        self.dir.mkdir(parents=True, exist_ok=True)
        name = "logo.jpg" if raw[:2] == b"\xff\xd8" else "logo.png"
        for old in ("logo.png", "logo.jpg"):
            (self.dir / old).unlink(missing_ok=True)
        (self.dir / name).write_bytes(raw)
        self.prefs.update({"logo": name})
        self._logo_cache = None
        return self.settings()

    def delete_logo(self) -> dict:
        if self.dir:
            for old in ("logo.png", "logo.jpg"):
                (self.dir / old).unlink(missing_ok=True)
        self.prefs.update({"logo": ""})
        self._logo_cache = None
        return self.settings()

    def logo_path(self) -> Path | None:
        name = self.prefs.get("logo")
        if not name or not self.dir:
            return None
        p = self.dir / name
        return p if p.exists() else None

    def logo_image(self):
        from . import pdf
        p = self.logo_path()
        if not p:
            return None
        mtime = p.stat().st_mtime
        if self._logo_cache and self._logo_cache[0] == mtime:
            return self._logo_cache[1]
        try:
            img = pdf.load_image(p.read_bytes())
        except Exception:  # noqa: BLE001
            log.warning("logo %s can't be used in the PDF", p)
            img = None
        self._logo_cache = (mtime, img)
        return img

    # ---- calculator --------------------------------------------------
    def source(self, product_id: int | None = None, file_id: int | None = None) -> dict:
        """What the calculator needs to know about a product or a library file."""
        if product_id:
            p = self.biz.product(product_id)
            return {"kind": "product", "product_id": p["id"], "file_id": p.get("file_id"), "name": p["name"],
                    "units_per_plate": p["units_per_plate"], "plate_minutes": p["plate_minutes"],
                    "filament_g": p["filament_g"], "list_price": p["price"], "material": ""}
        if file_id:
            lib = getattr(self.biz.app_state, "library", None) if self.biz.app_state is not None else None
            f = lib.get(file_id) if lib else None
            if not f:
                raise BusinessError(tr("File not found"), 404)
            plates = [p for p in (f.get("plates") or []) if p.get("est_time_s") or p.get("filament_g")]
            secs = sum(p.get("est_time_s") or 0 for p in plates) if len(plates) > 1 else (f.get("est_time_s") or 0)
            grams = sum(p.get("filament_g") or 0 for p in plates) if len(plates) > 1 else (f.get("filament_g") or 0)
            name = f.get("name") or f.get("filename") or ""
            return {"kind": "file", "file_id": f["id"], "product_id": None, "name": name,
                    "units_per_plate": 1, "plate_minutes": round(secs / 60, 1), "filament_g": round(grams, 1),
                    "plates_in_file": max(1, len(plates)), "material": (f.get("filament_types") or [""])[0],
                    "thumbnail_url": f.get("thumbnail_url"), "sliced": f.get("sliced", True)}
        raise BusinessError(tr("Choose a product or a file"), 400)

    def calculate(self, inp: dict, rates_override: dict | None = None) -> dict:
        rates = self.rates()
        if rates_override:
            rates.update({k: v for k, v in rates_override.items() if v is not None})
        job_fields = {k: inp[k] for k in ("qty", "units_per_plate", "plate_minutes", "filament_g", "price_per_kg",
                                          "extra_per_unit", "finish_minutes_per_unit", "setup_fee", "markup_pct",
                                          "private") if inp.get(k) is not None}
        job_fields.setdefault("price_per_kg", rates["price_per_kg"])
        out = pricing.calculate(pricing.Job(**job_fields), pricing.Rates.from_dict(rates))
        out["currency"] = rates["currency"]
        out["printers"] = self.db.one("SELECT COUNT(*) AS n FROM printers")["n"]
        return out

    # ---- documents ---------------------------------------------------
    def _get(self, did: int) -> dict:
        d = self.db.one("SELECT * FROM business_docs WHERE id = ?", (did,))
        if not d:
            raise BusinessError(tr("Document not found"), 404)
        return d

    def _lines(self, did: int) -> list[dict]:
        out = []
        for ln in self.db.query("SELECT * FROM business_doc_lines WHERE doc_id = ? ORDER BY pos, id", (did,)):
            ln["calc"] = json.loads(ln["calc"]) if ln["calc"] else None
            ln["total"] = round(ln["qty"] * ln["unit_price"], 2)
            out.append(ln)
        return out

    @staticmethod
    def totals(d: dict, lines: list[dict]) -> dict:
        subtotal = sum(ln["qty"] * ln["unit_price"] for ln in lines)
        discount = subtotal * (d["discount_pct"] or 0) / 100
        net = subtotal - discount
        vat = net * (d["vat_pct"] or 0) / 100
        known = [ln for ln in lines if ln.get("cost") is not None]
        cost = sum(ln["qty"] * ln["cost"] for ln in known)
        return {
            "subtotal": round(subtotal, 2), "discount": round(discount, 2), "net": round(net, 2),
            "vat": round(vat, 2), "total": round(net + vat, 2),
            "cost": round(cost, 2) if known else None,
            "profit": round(net - cost, 2) if known and len(known) == len(lines) else None,
        }

    def _view(self, d: dict, lines: list[dict] | None = None) -> dict:
        lines = lines if lines is not None else self._lines(d["id"])
        state = d["status"]
        today = _today().isoformat()
        if d["kind"] == "quote" and state == "sent" and d["due_date"] and d["due_date"] < today:
            state = "expired"
        if d["kind"] == "invoice" and state == "sent" and d["due_date"] and d["due_date"] < today:
            state = "overdue"
        links = {}
        for key in ("quote_id", "invoice_id"):
            if d[key]:
                o = self.db.one("SELECT id, kind, number FROM business_docs WHERE id = ?", (d[key],))
                if o:
                    links[key[:-3]] = o
        if d["order_id"]:
            o = self.db.one("SELECT id, number, status FROM business_orders WHERE id = ?", (d["order_id"],))
            if o:
                links["order"] = o
        made = self.db.query("SELECT id, kind, number, status FROM business_docs WHERE quote_id = ? OR invoice_id = ? "
                             "ORDER BY id", (d["id"], d["id"]))
        return {
            **d,
            "private": bool(d["private"]),
            "lines": lines,
            "state": state,
            "editable": self._editable(d),
            "links": links,
            "made": made,
            **self.totals(d, lines),
        }

    @staticmethod
    def _editable(d: dict) -> bool:
        if d["kind"] == "quote":
            return d["status"] in ("draft", "sent")
        return d["kind"] == "invoice" and d["status"] == "draft"

    def docs(self, kind: str | None = None, status: str | None = None, q: str = "") -> list[dict]:
        where, params = ["1=1"], []
        if kind == "invoices":
            where.append("kind IN ('invoice', 'credit')")
        elif kind:
            where.append("kind = ?")
            params.append(kind)
        if status == "open":
            where.append("status IN ('draft', 'sent')")
        elif status:
            where.append("status = ?")
            params.append(status)
        if q:
            like = f"%{q.strip()}%"
            where.append("(number LIKE ? OR customer LIKE ? OR company LIKE ? OR title LIKE ? OR email LIKE ?)")
            params += [like] * 5
        rows = self.db.query(f"SELECT * FROM business_docs WHERE {' AND '.join(where)} "
                             "ORDER BY CASE status WHEN 'draft' THEN 0 WHEN 'sent' THEN 1 ELSE 2 END, "
                             "COALESCE(issue_date, '') DESC, id DESC", params)
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        lines: dict[int, list[dict]] = {i: [] for i in ids}
        for ln in self.db.query(f"SELECT * FROM business_doc_lines WHERE doc_id IN ({','.join('?' * len(ids))}) "
                                "ORDER BY pos, id", ids):
            ln["calc"] = None
            ln["total"] = round(ln["qty"] * ln["unit_price"], 2)
            lines[ln["doc_id"]].append(ln)
        out = []
        for d in rows:
            v = self._view(d, lines[d["id"]])
            v["line_count"] = len(v.pop("lines"))
            out.append(v)
        return out

    def doc(self, did: int) -> dict:
        return self._view(self._get(did))

    def _clean(self, f: dict) -> dict:
        out = {}
        for k, v in f.items():
            if k not in DOC_FIELDS or v is None:
                continue
            if isinstance(v, str):
                v = v.strip()
            if k in ("issue_date", "due_date"):
                v = _date(v)
            elif k == "private":
                v = int(bool(v))
            elif k in ("vat_pct", "discount_pct"):
                v = float(v)
                if not 0 <= v <= 100:
                    raise BusinessError(tr("Use a percentage between 0 and 100"), 400)
            elif k == "lang" and v not in ("en", "da"):
                v = "en"
            out[k] = v
        return out

    def _set_lines(self, did: int, lines: list[dict]):
        self.db.execute("DELETE FROM business_doc_lines WHERE doc_id = ?", (did,))
        for i, ln in enumerate(lines):
            desc = str(ln.get("description") or "").strip()
            if not desc and not ln.get("unit_price"):
                continue
            unit = ln.get("unit") if ln.get("unit") in UNITS else "pcs"
            calc = ln.get("calc")
            self.db.execute(
                "INSERT INTO business_doc_lines (doc_id, pos, description, qty, unit, unit_price, cost, product_id, "
                "file_id, calc) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (did, i, desc, float(ln.get("qty") or 0), unit, float(ln.get("unit_price") or 0),
                 None if ln.get("cost") is None else float(ln["cost"]), ln.get("product_id") or None,
                 ln.get("file_id") or None, json.dumps(calc) if calc else ""))

    def _next_number(self, kind: str) -> str:
        key = "quote" if kind == "quote" else "invoice"
        s = self.prefs.all()
        prefix, n = s[f"{key}_prefix"], int(s[f"next_{key}_number"])
        kinds = ("quote",) if kind == "quote" else ("invoice", "credit")
        while self.db.one(f"SELECT 1 FROM business_docs WHERE number = ? AND kind IN ({','.join('?' * len(kinds))})",
                          (f"{prefix}{n}", *kinds)):
            n += 1
        self.prefs.update({f"next_{key}_number": n + 1})
        return f"{prefix}{n}"

    def add_doc(self, kind: str, fields: dict, lines: list[dict] | None = None, **links) -> dict:
        if kind not in ("quote", "invoice"):
            raise BusinessError(tr("Invalid type"), 400)
        s = self.prefs.all()
        f = {"vat_pct": self.rates()["vat_pct"], "lang": s["language"] or current_language(),
             "note": s["quote_terms"] if kind == "quote" else s["invoice_note"]}
        f.update(self._clean(fields))
        if f.get("lang") not in ("en", "da"):
            f["lang"] = "en"
        if kind == "quote":
            f["number"] = self._next_number("quote")
            f.setdefault("issue_date", _today().isoformat())
            if not f.get("due_date"):
                days = int(s["quote_valid_days"] or 0)
                f["due_date"] = (dt.date.fromisoformat(f["issue_date"]) + dt.timedelta(days=days)).isoformat() if days else None
        f.update({k: v for k, v in links.items() if k in ("quote_id", "invoice_id", "order_id") and v})
        now = _now()
        cols = ["kind", *f, "created_at", "updated_at"]
        did = self.db.execute(f"INSERT INTO business_docs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                              (kind, *f.values(), now, now))
        self._set_lines(did, lines or [])
        self.biz.changed()
        return self.doc(did)

    def update_doc(self, did: int, fields: dict, lines: list[dict] | None = None) -> dict:
        d = self._get(did)
        f = self._clean(fields)
        if not self._editable(d):
            f = {k: v for k, v in f.items() if k in LOCKED_OK}
            lines = None
        if f:
            f["updated_at"] = _now()
            self.db.execute(f"UPDATE business_docs SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?", (*f.values(), did))
        if lines is not None:
            self._set_lines(did, lines)
        self.biz.changed()
        return self.doc(did)

    def delete_doc(self, did: int):
        d = self._get(did)
        if d["kind"] != "quote" and d["status"] != "draft":
            raise BusinessError(tr("An issued invoice can't be deleted. Make a credit note instead."))
        self.db.execute("DELETE FROM business_docs WHERE id = ?", (did,))
        self.biz.changed()

    def _set(self, did: int, **f):
        f["updated_at"] = _now()
        self.db.execute(f"UPDATE business_docs SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?", (*f.values(), did))
        self.biz.changed()

    # ---- actions -----------------------------------------------------
    def mark_sent(self, did: int) -> dict:
        d = self._get(did)
        if d["kind"] == "invoice":
            return self.issue(did)
        if d["kind"] != "quote" or d["status"] not in ("draft", "sent"):
            raise BusinessError(tr("This can't be done now"))
        self._set(did, status="sent", sent_at=d["sent_at"] or _now())
        return self.doc(did)

    def issue(self, did: int) -> dict:
        """Give a draft invoice its number and lock it."""
        d = self._get(did)
        if d["kind"] != "invoice" or d["status"] != "draft":
            raise BusinessError(tr("Only a draft invoice can be issued"))
        lines = self._lines(did)
        if not lines:
            raise BusinessError(tr("Add at least one line first"), 400)
        if not (d["customer"] or d["company"]):
            raise BusinessError(tr("Enter who the invoice is for"), 400)
        issue = d["issue_date"] or _today().isoformat()
        due = d["due_date"]
        if not due:
            days = int(self.prefs.get("payment_days") or 0)
            due = (dt.date.fromisoformat(issue) + dt.timedelta(days=days)).isoformat()
        self._set(did, number=self._next_number("invoice"), status="sent", issue_date=issue, due_date=due, sent_at=_now())
        return self.doc(did)

    def decide(self, did: int, accepted: bool, make_order: bool = False, make_invoice: bool = False) -> dict:
        d = self._get(did)
        if d["kind"] != "quote" or d["status"] not in ("draft", "sent"):
            raise BusinessError(tr("This can't be done now"))
        if not accepted:
            self._set(did, status="declined", decided_at=_now())
            return self.doc(did)
        order_id = None
        if make_order:
            order_id = self._order_from_quote(d)
        self._set(did, status="accepted", decided_at=_now(), **({"order_id": order_id} if order_id else {}))
        if make_invoice:
            self.invoice_from(did)
        return self.doc(did)

    def undo_decision(self, did: int) -> dict:
        d = self._get(did)
        if d["kind"] != "quote" or d["status"] not in ("accepted", "declined"):
            raise BusinessError(tr("This can't be done now"))
        self._set(did, status="sent" if d["sent_at"] else "draft", decided_at=None)
        return self.doc(did)

    def order_lines(self, d: dict) -> tuple[list[dict], list[str]]:
        """Lines of a quote that can be produced: products, or library files (made into a product)."""
        ok, skipped = [], []
        for ln in self._lines(d["id"]):
            if ln["product_id"] and self.db.one("SELECT 1 FROM business_products WHERE id = ?", (ln["product_id"],)):
                ok.append(ln)
            elif ln["file_id"] or ln["calc"]:
                ok.append(ln)
            else:
                skipped.append(ln["description"])
        return [ln for ln in ok if ln["unit"] == "pcs" and ln["qty"] >= 1], skipped

    def _order_from_quote(self, d: dict) -> int | None:
        lines, _ = self.order_lines(d)
        if not lines:
            raise BusinessError(tr("None of the lines can be produced. Lines from the calculator or with a product can."), 400)
        order_lines = []
        for ln in lines:
            pid = ln["product_id"]
            if not pid:
                c = ln["calc"] or {}
                p = self.biz.add_product(
                    name=ln["description"][:100] or tr("Custom print"), file_id=ln["file_id"],
                    units_per_plate=max(1, int(c.get("units_per_plate") or 1)),
                    plate_minutes=float(c.get("plate_minutes") or 0), filament_g=float(c.get("filament_g") or 0),
                    price=ln["unit_price"], unit_cost=ln["cost"],
                    notes=tr("Made from quote {n}", n=d["number"]))
                pid = p["id"]
                self.db.execute("UPDATE business_doc_lines SET product_id = ? WHERE id = ?", (pid, ln["id"]))
            order_lines.append({"product_id": pid, "qty": int(round(ln["qty"])), "unit_price": ln["unit_price"]})
        o = self.biz.add_order(order_lines, channel=tr("Quote"), note=tr("From quote {n}", n=d["number"]),
                               **{k: d[k] for k in ("customer", "company", "address", "zip", "city", "country",
                                                    "email", "phone")})
        return o["id"]

    def invoice_from(self, did: int) -> dict:
        """A draft invoice with the lines and customer of a quote."""
        d = self._get(did)
        if d["kind"] != "quote":
            raise BusinessError(tr("This can't be done now"))
        fields = {k: d[k] for k in (*CUSTOMER_FIELDS, "title", "reference", "vat_pct", "private", "discount_pct", "lang")}
        fields["intro"] = ""
        lines = [{k: ln[k] for k in ("description", "qty", "unit", "unit_price", "cost", "product_id", "file_id", "calc")}
                 for ln in self._lines(did)]
        return self.add_doc("invoice", fields, lines, quote_id=did, order_id=d["order_id"])

    def invoice_from_order(self, oid: int) -> dict:
        o = self.biz.order(oid)
        if o["status"] == "cancelled":
            raise BusinessError(tr("The order is cancelled"))
        existing = self.db.one("SELECT id FROM business_docs WHERE order_id = ? AND kind = 'invoice' AND status != 'credited'",
                               (oid,))
        if existing:
            return self.doc(existing["id"])
        fields = {k: o.get(k, "") for k in ("customer", "company", "address", "zip", "city", "country", "email", "phone")}
        fields["reference"] = tr("Order {n}", n=o["number"])
        vat = 1 + self.rates()["vat_pct"] / 100
        # shop prices are what the customer paid, so they include VAT
        fields["private"] = True
        lines = [{"description": ln["name"], "qty": ln["qty"], "unit": "pcs",
                  "unit_price": round(ln["unit_price"] / vat, 4), "product_id": ln["product_id"]}
                 for ln in o["lines"]]
        return self.add_doc("invoice", fields, lines, order_id=oid)

    def mark_paid(self, did: int, paid: bool = True) -> dict:
        d = self._get(did)
        if d["kind"] != "invoice" or d["status"] not in ("sent", "paid"):
            raise BusinessError(tr("Issue the invoice first"))
        self._set(did, status="paid" if paid else "sent", paid_at=_now() if paid else None)
        return self.doc(did)

    def credit(self, did: int) -> dict:
        """Cancel an issued invoice with a credit note for the full amount."""
        d = self._get(did)
        if d["kind"] != "invoice" or d["status"] not in ("sent", "paid"):
            raise BusinessError(tr("Only an issued invoice can be credited"))
        fields = {k: d[k] for k in (*CUSTOMER_FIELDS, "title", "reference", "vat_pct", "private", "discount_pct", "lang")}
        fields["note"] = ""
        lines = [{k: ln[k] for k in ("description", "qty", "unit", "unit_price", "cost", "product_id", "file_id")}
                 for ln in self._lines(did)]
        now = _now()
        today = _today().isoformat()
        cols = ["kind", "number", "status", *fields, "issue_date", "invoice_id", "created_at", "updated_at", "sent_at"]
        cid = self.db.execute(
            f"INSERT INTO business_docs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            ("credit", self._next_number("credit"), "sent", *[int(v) if isinstance(v, bool) else v for v in fields.values()],
             today, did, now, now, now))
        self._set_lines(cid, lines)
        self._set(did, status="credited")
        return self.doc(cid)

    def duplicate(self, did: int) -> dict:
        d = self._get(did)
        kind = "invoice" if d["kind"] == "credit" else d["kind"]
        fields = {k: d[k] for k in (*CUSTOMER_FIELDS, "title", "reference", "intro", "note", "vat_pct", "private",
                                    "discount_pct", "lang")}
        lines = [{k: ln[k] for k in ("description", "qty", "unit", "unit_price", "cost", "product_id", "file_id", "calc")}
                 for ln in self._lines(did)]
        return self.add_doc(kind, fields, lines)

    def customers(self, q: str = "") -> list[dict]:
        """Earlier customers (from documents and orders), for filling in a new document."""
        like = f"%{q.strip()}%"
        rows = self.db.query(
            "SELECT customer, company, vat_number, address, zip, city, country, email, phone, MAX(t) AS t FROM ("
            " SELECT customer, company, vat_number, address, zip, city, country, email, phone, updated_at AS t FROM business_docs"
            " UNION ALL SELECT customer, company, '' AS vat_number, address, zip, city, country, email, phone, created_at AS t"
            " FROM business_orders) WHERE (customer != '' OR company != '') AND (customer LIKE ? OR company LIKE ? OR email LIKE ?)"
            " GROUP BY LOWER(customer), LOWER(company) ORDER BY t DESC LIMIT 30", (like, like, like))
        for r in rows:
            r.pop("t", None)
        return rows

    def overview(self) -> dict:
        quotes = self.docs("quote", "sent")
        invoices = self.docs("invoice", "sent")
        drafts = self.db.one("SELECT COUNT(*) AS n FROM business_docs WHERE status = 'draft'")["n"]
        month = _today().replace(day=1).isoformat()
        paid = self.db.query("SELECT * FROM business_docs WHERE kind = 'invoice' AND status = 'paid' AND issue_date >= ?",
                             (month,))
        credited = self.db.query("SELECT * FROM business_docs WHERE kind = 'credit' AND issue_date >= ?", (month,))
        invoiced = self.db.query("SELECT * FROM business_docs WHERE kind = 'invoice' AND status IN ('sent','paid','credited') "
                                 "AND issue_date >= ?", (month,))
        net = lambda rows: sum(self.totals(d, self._lines(d["id"]))["net"] for d in rows)  # noqa: E731
        return {
            "quotes_waiting": len([q for q in quotes if q["state"] == "sent"]),
            "quotes_expired": len([q for q in quotes if q["state"] == "expired"]),
            "quotes_value": round(sum(q["net"] for q in quotes if q["state"] == "sent"), 2),
            "unpaid": len(invoices),
            "unpaid_value": round(sum(i["total"] for i in invoices), 2),
            "overdue": len([i for i in invoices if i["state"] == "overdue"]),
            "overdue_value": round(sum(i["total"] for i in invoices if i["state"] == "overdue"), 2),
            "drafts": drafts,
            "invoiced_month": round(net(invoiced) - net(credited), 2),
            "paid_month": round(net(paid), 2),
        }

    # ---- PDF ---------------------------------------------------------
    def pdf(self, did: int) -> tuple[bytes, str]:
        from .docpdf import render
        d = self.doc(did)
        s = self.settings()
        data = render(d, s, self.logo_image())
        name = {"quote": tr("Quote", lang=d["lang"]), "invoice": tr("Invoice", lang=d["lang"]),
                "credit": tr("Credit note", lang=d["lang"])}[d["kind"]]
        num = d["number"] or tr("draft", lang=d["lang"])
        return data, f"{name} {num}.pdf"


def _normalize_logo(raw: bytes) -> bytes:
    """With Pillow installed: any picture becomes a PNG of at most 1000 px. Without: kept as it is."""
    try:
        from io import BytesIO

        from PIL import Image as PILImage
    except ImportError:
        return raw
    try:
        im = PILImage.open(BytesIO(raw))
        im.load()
    except Exception:  # noqa: BLE001
        return raw
    if im.mode not in ("RGB", "RGBA", "L", "LA"):
        im = im.convert("RGBA")
    im.thumbnail((1000, 1000))
    buf = BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()
