"""Business logic: products, production runs, finished-goods stock, orders, packing and shipping.

Stock is a ledger (business_stock_moves): on hand = sum of moves. Open orders reserve stock
in the order they came in (oldest first), so the UI can tell which orders are ready to pack.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import PurePath

from .. import currency
from ..db import Database
from ..settings import Settings
from . import packing
from ..i18n import tr

RUN_OPEN = ("planned", "active", "paused")
ORDER_STATUSES = ("open", "packed", "shipped", "cancelled")

# Business settings live in the settings table under the key "business" (JSON).
# Whether the module is on is the shared module switch "modules.business" (app/settings.py).
DEFAULT_SETTINGS = {
    "currency": "kr",
    "filament_price_per_kg": 180.0,
    "next_order_number": 1001,
    "order_prefix": "",
    "capacity_printers": [],  # printers the capacity calendar counts; empty = all
    "sender": {"name": "", "address": "", "zip": "", "city": "", "country": "Danmark", "phone": "", "email": ""},
}


class BusinessError(Exception):
    """A user-facing problem (message in Danish)."""

    def __init__(self, msg: str, code: int = 409):
        super().__init__(msg)
        self.code = code


def norm_name(name: str | None) -> str:
    """Job/file name in a comparable form: no folder, no print-file extension, lower case."""
    if not name:
        return ""
    n = PurePath(str(name).replace("\\", "/")).name.lower().strip()
    n = re.sub(r"(\.gcode)?(\.3mf|\.gcode|\.bgcode|\.ufp)$", "", n)
    return re.sub(r"\s+", " ", n).strip()


def _now() -> float:
    return time.time()


class BusinessService:
    def __init__(self, db: Database, manager=None):
        self.db = db
        self.manager = manager
        self.app_state = None  # set by routes.register; gives access to the queue and library when present
        if manager is not None:
            manager.events.subscribe(self.on_event)

    # ---- settings ----------------------------------------------------
    def settings(self) -> dict:
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        stored = Settings(self.db).get("business") or {}
        s.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS and k != "sender"})
        s["sender"] = {**s["sender"], **stored.get("sender", {})}
        if "filament_price_per_kg" not in stored:
            # until the owner sets one here, use the filament price from setup / Filament settings,
            # so product costs, the price calculator and statistics agree
            s["filament_price_per_kg"] = float(Settings(self.db).get("filament.default_price_per_kg") or 180.0)
        s["currency"], s["currency_code"] = currency.symbol(self.db), currency.code(self.db)  # one for the whole app
        s["enabled"] = self.enabled
        return s

    def update_settings(self, changes: dict) -> dict:
        # keep only what the owner set, so unset values keep following their defaults
        stored = Settings(self.db).get("business") or {}
        s = {k: v for k, v in stored.items() if k in DEFAULT_SETTINGS}
        s["sender"] = {**DEFAULT_SETTINGS["sender"], **stored.get("sender", {})}
        for k, v in changes.items():
            if v is None:
                continue
            if k == "enabled":
                st = Settings(self.db)
                st.set("modules.business", bool(v))
                if self.manager is not None:
                    self.manager.broadcast({"type": "settings", "settings": st.all()})
            elif k == "currency":
                currency.set_code(self.db, v)
            elif k in DEFAULT_SETTINGS:
                s[k] = {**s["sender"], **v} if k == "sender" else v
        Settings(self.db).set("business", s)
        self.changed()
        return self.settings()

    @property
    def enabled(self) -> bool:
        return Settings(self.db).module_enabled("business")

    def changed(self):
        if self.manager is not None:
            self.manager.broadcast({"type": "business.update"})

    # ---- products ----------------------------------------------------
    PRODUCT_FIELDS = ("name", "sku", "file_id", "file_match", "units_per_plate", "plate_minutes", "filament_g",
                      "price", "unit_cost", "weight_g", "length_mm", "width_mm", "height_mm", "min_stock",
                      "notes", "archived")

    def _check_product(self, f: dict, pid: int | None = None):
        if "name" in f and not str(f["name"]).strip():
            raise BusinessError(tr("The product needs a name"), 400)
        if f.get("units_per_plate") is not None and f["units_per_plate"] < 1:
            raise BusinessError(tr("There must be at least 1 piece per plate"), 400)
        sku = (f.get("sku") or "").strip()
        if sku:
            dup = self.db.one("SELECT id FROM business_products WHERE sku = ? AND id != ?", (sku, pid or 0))
            if dup:
                raise BusinessError(tr("SKU {sku} is already used", sku=sku), 400)

    def _library_name(self, file_id) -> str:
        lib = getattr(self.app_state, "library", None) if self.app_state is not None else None
        if not lib or not file_id:
            return ""
        try:
            f = lib.get(file_id)
        except Exception:  # noqa: BLE001 - library is another module; never fail a save because of it
            return ""
        if not f:
            return ""
        return str(f.get("filename") or f.get("name") or "")

    def add_product(self, **f) -> dict:
        self._check_product(f)
        f = {k: v for k, v in f.items() if k in self.PRODUCT_FIELDS}
        f["name"] = f["name"].strip()
        if not f.get("file_match"):
            f["file_match"] = self._library_name(f.get("file_id"))
        f["file_match"] = norm_name(f.get("file_match"))
        f["archived"] = int(bool(f.get("archived", False)))
        cols = list(f) + ["created_at"]
        pid = self.db.execute(f"INSERT INTO business_products ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                              (*f.values(), _now()))
        self.changed()
        return self.product(pid)

    def update_product(self, pid: int, **f) -> dict:
        self._get_product(pid)
        self._check_product(f, pid)
        f = {k: v for k, v in f.items() if k in self.PRODUCT_FIELDS}
        if "name" in f:
            f["name"] = f["name"].strip()
        if "file_match" in f or "file_id" in f:
            f["file_match"] = norm_name(f.get("file_match") or self._library_name(f.get("file_id")))
        if "archived" in f:
            f["archived"] = int(bool(f["archived"]))
        if f:
            self.db.execute(f"UPDATE business_products SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?",
                            (*f.values(), pid))
        self.changed()
        return self.product(pid)

    def delete_product(self, pid: int):
        self._get_product(pid)
        used = self.db.one("SELECT (SELECT COUNT(*) FROM business_order_lines WHERE product_id = :p) + "
                           "(SELECT COUNT(*) FROM business_runs WHERE product_id = :p) AS n", {"p": pid})
        if used["n"]:
            raise BusinessError(tr("The product is used in orders or production runs. Archive it instead."))
        self.db.execute("DELETE FROM business_products WHERE id = ?", (pid,))
        self.changed()

    def _get_product(self, pid: int) -> dict:
        p = self.db.one("SELECT * FROM business_products WHERE id = ?", (pid,))
        if not p:
            raise BusinessError(tr("Product not found"), 404)
        return p

    def unit_cost(self, p: dict) -> float:
        if p["unit_cost"] is not None:
            return p["unit_cost"]
        per_kg = float(self.settings()["filament_price_per_kg"] or 0)
        return round(p["filament_g"] / max(1, p["units_per_plate"]) * per_kg / 1000, 2)

    def _stock_numbers(self) -> dict[int, dict]:
        on_hand = {r["product_id"]: r["n"] for r in self.db.query(
            "SELECT product_id, SUM(qty) AS n FROM business_stock_moves GROUP BY product_id")}
        reserved = {r["product_id"]: r["n"] for r in self.db.query(
            "SELECT l.product_id, SUM(l.qty) AS n FROM business_order_lines l "
            "JOIN business_orders o ON o.id = l.order_id WHERE o.status = 'open' GROUP BY l.product_id")}
        making = {r["product_id"]: r["n"] for r in self.db.query(
            "SELECT product_id, SUM(MAX(target - good, 0)) AS n FROM business_runs "
            f"WHERE status IN {RUN_OPEN} GROUP BY product_id")}
        ids = set(on_hand) | set(reserved) | set(making)
        return {i: {"on_hand": on_hand.get(i, 0), "reserved": reserved.get(i, 0), "in_production": making.get(i, 0)}
                for i in ids}

    def _product_view(self, p: dict, stock: dict) -> dict:
        s = stock.get(p["id"], {"on_hand": 0, "reserved": 0, "in_production": 0})
        available = s["on_hand"] - s["reserved"]
        cost = self.unit_cost(p)
        return {
            **p,
            "archived": bool(p["archived"]),
            "on_hand": s["on_hand"],
            "reserved": s["reserved"],
            "available": available,
            "in_production": s["in_production"],
            # what we will have once open runs finish and open orders ship
            "projected": available + s["in_production"],
            "low": p["min_stock"] > 0 and available + s["in_production"] < p["min_stock"],
            "cost_per_unit": cost,
            "margin_per_unit": round(p["price"] - cost, 2) if p["price"] else None,
            "minutes_per_unit": round(p["plate_minutes"] / max(1, p["units_per_plate"]), 1),
            "has_size": min(p["length_mm"], p["width_mm"], p["height_mm"]) > 0,
        }

    def products(self, include_archived=False) -> list[dict]:
        rows = self.db.query("SELECT * FROM business_products " + ("" if include_archived else "WHERE archived = 0 ")
                             + "ORDER BY archived, name COLLATE NOCASE")
        stock = self._stock_numbers()
        return [self._product_view(p, stock) for p in rows]

    def product(self, pid: int) -> dict:
        return self._product_view(self._get_product(pid), self._stock_numbers())

    # ---- stock -------------------------------------------------------
    def move(self, product_id: int, qty: int, reason: str, run_id=None, order_id=None, note=""):
        if qty:
            self.db.execute("INSERT INTO business_stock_moves (product_id, qty, reason, run_id, order_id, note, created_at) "
                            "VALUES (?,?,?,?,?,?,?)", (product_id, qty, reason, run_id, order_id, note, _now()))

    def adjust_stock(self, product_id: int, qty: int | None = None, set_to: int | None = None, note: str = "") -> dict:
        p = self.product(product_id)
        if set_to is not None:
            if set_to < 0:
                raise BusinessError(tr("Stock can't be negative"), 400)
            qty = set_to - p["on_hand"]
        if not qty:
            return p
        if p["on_hand"] + qty < 0:
            raise BusinessError(tr("There are only {n} pcs in stock", n=p['on_hand']), 400)
        self.move(product_id, qty, "adjust", note=note or (tr("Stock count") if set_to is not None else ""))
        self.changed()
        return self.product(product_id)

    def moves(self, product_id: int | None = None, limit: int = 200) -> list[dict]:
        where, params = ("WHERE m.product_id = ?", [product_id]) if product_id else ("", [])
        return self.db.query(
            "SELECT m.*, p.name AS product_name, o.number AS order_number FROM business_stock_moves m "
            "JOIN business_products p ON p.id = m.product_id LEFT JOIN business_orders o ON o.id = m.order_id "
            f"{where} ORDER BY m.created_at DESC, m.id DESC LIMIT ?", (*params, limit))

    # ---- production runs ---------------------------------------------
    def add_run(self, product_id: int, target: int, printers: int = 1, due_date: str | None = None,
                note: str = "", order_id: int | None = None, status: str = "active", send_to_queue: bool = False) -> dict:
        self._get_product(product_id)
        if target < 1:
            raise BusinessError(tr("Quantity must be at least 1"), 400)
        if status not in ("planned", "active"):
            raise BusinessError(tr("Invalid status"), 400)
        rid = self.db.execute(
            "INSERT INTO business_runs (product_id, order_id, target, printers, status, due_date, note, created_at, started_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (product_id, order_id, target, max(1, printers), status, due_date or None, note, _now(),
             _now() if status == "active" else None))
        if send_to_queue:
            self.send_run_to_queue(rid)
        self.changed()
        return self.run(rid)

    def _get_run(self, rid: int) -> dict:
        r = self.db.one("SELECT * FROM business_runs WHERE id = ?", (rid,))
        if not r:
            raise BusinessError(tr("Production run not found"), 404)
        return r

    def update_run(self, rid: int, **f) -> dict:
        r = self._get_run(rid)
        f = {k: v for k, v in f.items() if k in ("target", "printers", "due_date", "note", "status") and v is not None}
        if "target" in f and f["target"] < 1:
            raise BusinessError(tr("Quantity must be at least 1"), 400)
        if "status" in f:
            if f["status"] not in ("planned", "active", "paused", "done", "cancelled"):
                raise BusinessError(tr("Invalid status"), 400)
            if f["status"] == "active" and not r["started_at"]:
                f["started_at"] = _now()
            if f["status"] in ("done", "cancelled"):
                f["completed_at"] = _now()
                if r["queued"]:
                    self._cancel_queue(rid)
            elif r["status"] in ("done", "cancelled"):
                f["completed_at"] = None
        if f:
            self.db.execute(f"UPDATE business_runs SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?", (*f.values(), rid))
        self._maybe_complete(rid)
        self.changed()
        return self.run(rid)

    def delete_run(self, rid: int):
        r = self._get_run(rid)
        if r["good"] or r["scrap"]:
            raise BusinessError(tr("The run has already produced items. Close or cancel it instead."))
        if r["queued"]:
            self._cancel_queue(rid)
        self.db.execute("DELETE FROM business_runs WHERE id = ?", (rid,))
        self.changed()

    def register(self, rid: int, good: int = 0, scrap: int = 0, plates_ok: int = 0, plates_failed: int = 0,
                 note: str = "") -> dict:
        """Count units for a run. Good units go on stock; scrap is only counted for quality stats."""
        r = self._get_run(rid)
        if r["status"] in ("done", "cancelled") and (good > 0 or plates_ok > 0):
            raise BusinessError(tr("The run is closed"))
        if r["good"] + good < 0 or r["scrap"] + scrap < 0:
            raise BusinessError(tr("Can't subtract more than has been recorded"), 400)
        if good < 0:
            p = self.product(r["product_id"])
            if p["on_hand"] + good < 0:
                raise BusinessError(tr("The units have already been taken from stock"), 400)
        self.db.execute("UPDATE business_runs SET good = good + ?, scrap = scrap + ?, plates_ok = plates_ok + ?, "
                        "plates_failed = plates_failed + ?, status = CASE WHEN status = 'planned' THEN 'active' ELSE status END, "
                        "started_at = COALESCE(started_at, ?) WHERE id = ?",
                        (good, scrap, plates_ok, plates_failed, _now(), rid))
        self.move(r["product_id"], good, "produced", run_id=rid, note=note)
        self._maybe_complete(rid)
        self.changed()
        return self.run(rid)

    def _maybe_complete(self, rid: int):
        r = self._get_run(rid)
        if r["status"] in RUN_OPEN and r["good"] >= r["target"]:
            self.db.execute("UPDATE business_runs SET status = 'done', completed_at = ? WHERE id = ?", (_now(), rid))
            if r["queued"]:
                self._cancel_queue(rid)

    def _run_view(self, r: dict, p: dict) -> dict:
        upp = max(1, p["units_per_plate"])
        remaining = max(0, r["target"] - r["good"])
        plates_left = math.ceil(remaining / upp)
        eta = None
        if r["status"] in ("active", "planned") and remaining:
            per_plate_s = p["plate_minutes"] * 60
            # once a few plates are done, the real pace beats the estimate
            elapsed = _now() - r["started_at"] if r["started_at"] else 0
            if r["plates_ok"] >= 3 and elapsed >= 2 * per_plate_s:
                per_plate_s = elapsed / r["plates_ok"] * r["printers"]
            if per_plate_s:
                eta = _now() + plates_left * per_plate_s / max(1, r["printers"])
        queue = self._queue_items(r["id"]) if r["queued"] else []
        total_plates = r["plates_ok"] + r["plates_failed"]
        return {
            **r,
            "queued": bool(r["queued"]),
            "product_name": p["name"],
            "units_per_plate": upp,
            "remaining": remaining,
            "plates_left": plates_left,
            "progress": min(100.0, round(100 * r["good"] / r["target"], 1)),
            "scrap_pct": round(100 * r["scrap"] / (r["good"] + r["scrap"]), 1) if r["good"] + r["scrap"] else 0,
            "fail_pct": round(100 * r["plates_failed"] / total_plates, 1) if total_plates else 0,
            "eta": eta,
            "late": bool(eta and r["due_date"] and time.strftime("%Y-%m-%d", time.localtime(eta)) > r["due_date"]),
            "queue_printing": sum(int(i.get("printing") or 0) for i in queue),
            "queue_remaining": sum(int(i.get("remaining") or 0) for i in queue),
        }

    def runs(self, status: str | None = None, product_id: int | None = None) -> list[dict]:
        where, params = [], []
        if status == "open":
            where.append(f"r.status IN {RUN_OPEN}")
        elif status:
            where.append("r.status = ?")
            params.append(status)
        if product_id:
            where.append("r.product_id = ?")
            params.append(product_id)
        rows = self.db.query("SELECT r.* FROM business_runs r " + (f"WHERE {' AND '.join(where)} " if where else "")
                             + "ORDER BY CASE r.status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 WHEN 'planned' THEN 2 ELSE 3 END, "
                             "COALESCE(r.due_date, '9999'), r.created_at", params)
        prods = {p["id"]: p for p in self.db.query("SELECT * FROM business_products")}
        return [self._run_view(r, prods[r["product_id"]]) for r in rows]

    def run(self, rid: int) -> dict:
        r = self._get_run(rid)
        return self._run_view(r, self._get_product(r["product_id"]))

    # ---- print queue integration (app/queue, when installed) ---------
    @property
    def queue(self):
        return getattr(self.app_state, "queue", None) if self.app_state is not None else None

    def _queue_items(self, rid: int) -> list[dict]:
        q = self.queue
        if not q:
            return []
        try:
            return list(q.items(tag=f"business_run:{rid}"))
        except Exception:  # noqa: BLE001
            return []

    def _cancel_queue(self, rid: int):
        q = self.queue
        if q:
            try:
                q.cancel_by_tag(f"business_run:{rid}")
            except Exception:  # noqa: BLE001
                pass

    def send_run_to_queue(self, rid: int, priority: int = 0) -> dict:
        q = self.queue
        if not q:
            raise BusinessError(tr("The print queue isn't installed"))
        r = self.run(rid)
        p = self._get_product(r["product_id"])
        if not p["file_id"]:
            raise BusinessError(tr("Choose a print file for the product first"))
        if r["status"] in ("done", "cancelled"):
            raise BusinessError(tr("The run is closed"))
        already = r["queue_remaining"] + r["queue_printing"] if r["queued"] else 0
        plates = r["plates_left"] - already
        if plates <= 0:
            raise BusinessError(tr("All plates in the run are already in the queue"))
        try:
            q.add_item(file_id=p["file_id"], copies=plates, priority=priority, tag=f"business_run:{rid}",
                       note=f"{p['name']}: {r['target']} stk.")
        except ValueError as e:  # e.g. the product's file was deleted from the library
            raise BusinessError(str(e)) from e
        self.db.execute("UPDATE business_runs SET queued = 1, status = 'active', started_at = COALESCE(started_at, ?) "
                        "WHERE id = ?", (_now(), rid))
        self.changed()
        return self.run(rid)

    # ---- printer events ----------------------------------------------
    def on_event(self, event: str, printer_id: int, data: dict):
        if not self.enabled:
            return
        if event == "queue_item_finished":
            tag = data.get("tag") or ""
            if tag.startswith("business_run:"):
                self._plate_done(int(tag.split(":", 1)[1]), data.get("outcome") == "success")
        elif event == "job_finished" and data.get("outcome") in ("success", "failed"):
            self._job_by_name(data.get("name"), data["outcome"] == "success")

    def _plate_done(self, rid: int, ok: bool):
        r = self.db.one("SELECT * FROM business_runs WHERE id = ?", (rid,))
        if not r or r["status"] in ("done", "cancelled"):
            return
        if ok:
            upp = self.db.one("SELECT units_per_plate FROM business_products WHERE id = ?", (r["product_id"],))
            self.register(rid, good=max(1, upp["units_per_plate"]), plates_ok=1, note="Auto")
        else:
            self.register(rid, plates_failed=1)

    def _job_by_name(self, name: str | None, ok: bool):
        """A print that was not started by the queue: match it to a product by file name."""
        n = norm_name(name)
        if not n:
            return
        prods = self.db.query("SELECT * FROM business_products WHERE file_match = ? AND archived = 0", (n,))
        for p in prods:
            runs = self.db.query(f"SELECT * FROM business_runs WHERE product_id = ? AND status IN ('active', 'planned') "
                                 "ORDER BY COALESCE(due_date, '9999'), created_at", (p["id"],))
            if any(r["queued"] for r in runs):
                return  # the queue reports these prints itself
            if runs:
                self._plate_done(runs[0]["id"], ok)
                return

    # ---- orders ------------------------------------------------------
    ORDER_FIELDS = ("number", "channel", "customer", "company", "address", "zip", "city", "country", "email", "phone",
                    "note", "due_date", "carrier", "tracking")

    def _get_order(self, oid: int) -> dict:
        o = self.db.one("SELECT * FROM business_orders WHERE id = ?", (oid,))
        if not o:
            raise BusinessError(tr("Order not found"), 404)
        return o

    def _set_lines(self, oid: int, lines: list[dict]):
        clean = [ln for ln in lines if ln.get("qty", 0) > 0]
        if not clean:
            raise BusinessError(tr("The order needs at least one item"), 400)
        for ln in clean:
            self._get_product(ln["product_id"])
        self.db.execute("DELETE FROM business_order_lines WHERE order_id = ?", (oid,))
        for ln in clean:
            price = ln.get("unit_price")
            if price is None:
                price = self._get_product(ln["product_id"])["price"]
            self.db.execute("INSERT INTO business_order_lines (order_id, product_id, qty, unit_price) VALUES (?,?,?,?)",
                            (oid, ln["product_id"], int(ln["qty"]), price))

    def add_order(self, lines: list[dict], **f) -> dict:
        f = {k: (v.strip() if isinstance(v, str) else v) for k, v in f.items() if k in self.ORDER_FIELDS and v is not None}
        if not f.get("number"):
            s = self.settings()
            n = int(s["next_order_number"])
            while self.db.one("SELECT 1 FROM business_orders WHERE number = ?", (f"{s['order_prefix']}{n}",)):
                n += 1
            f["number"] = f"{s['order_prefix']}{n}"
            self.update_settings({"next_order_number": n + 1})
        elif self.db.one("SELECT 1 FROM business_orders WHERE number = ?", (f["number"],)):
            raise BusinessError(tr("Order number {number} already exists", number=f['number']), 400)
        if not lines:
            raise BusinessError(tr("The order needs at least one item"), 400)
        cols = list(f) + ["created_at"]
        oid = self.db.execute(f"INSERT INTO business_orders ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                              (*f.values(), _now()))
        try:
            self._set_lines(oid, lines)
        except BusinessError:
            self.db.execute("DELETE FROM business_orders WHERE id = ?", (oid,))
            raise
        self.changed()
        return self.order(oid)

    def update_order(self, oid: int, lines: list[dict] | None = None, **f) -> dict:
        o = self._get_order(oid)
        f = {k: (v.strip() if isinstance(v, str) else v) for k, v in f.items() if k in self.ORDER_FIELDS and v is not None}
        if "number" in f:
            if not f["number"]:
                raise BusinessError(tr("The order needs a number"), 400)
            if self.db.one("SELECT 1 FROM business_orders WHERE number = ? AND id != ?", (f["number"], oid)):
                raise BusinessError(tr("Order number {number} already exists", number=f['number']), 400)
        if lines is not None:
            if o["status"] != "open":
                raise BusinessError(tr("Items can only be changed before the order is packed"))
            self._set_lines(oid, lines)
        if f:
            self.db.execute(f"UPDATE business_orders SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?", (*f.values(), oid))
        self.changed()
        return self.order(oid)

    def delete_order(self, oid: int):
        o = self._get_order(oid)
        if o["status"] in ("packed", "shipped"):
            raise BusinessError(tr("A packed or shipped order can't be deleted. Cancel it instead."))
        self.db.execute("DELETE FROM business_orders WHERE id = ?", (oid,))
        self.changed()

    def _lines(self, oid: int) -> list[dict]:
        return self.db.query("SELECT l.*, p.name, p.sku, p.units_per_plate FROM business_order_lines l "
                             "JOIN business_products p ON p.id = l.product_id WHERE l.order_id = ? ORDER BY l.id", (oid,))

    def _allocation(self) -> dict[int, dict[int, int]]:
        """Open orders, oldest (or earliest due) first, take stock: {order_id: {product_id: missing}}."""
        free = {pid: s["on_hand"] for pid, s in self._stock_numbers().items()}
        out: dict[int, dict[int, int]] = {}
        for o in self.db.query("SELECT id FROM business_orders WHERE status = 'open' "
                               "ORDER BY COALESCE(due_date, '9999'), created_at, id"):
            missing = {}
            for ln in self.db.query("SELECT product_id, SUM(qty) AS qty FROM business_order_lines WHERE order_id = ? "
                                    "GROUP BY product_id", (o["id"],)):
                have = max(0, free.get(ln["product_id"], 0))
                take = min(have, ln["qty"])
                free[ln["product_id"]] = have - take
                if ln["qty"] > take:
                    missing[ln["product_id"]] = ln["qty"] - take
            out[o["id"]] = missing
        return out

    def _order_view(self, o: dict, alloc: dict, lines: list[dict] | None = None) -> dict:
        lines = lines if lines is not None else self._lines(o["id"])
        missing = alloc.get(o["id"], {})
        making = {}
        for r in self.db.query(f"SELECT product_id, SUM(MAX(target - good, 0)) AS n FROM business_runs "
                               f"WHERE order_id = ? AND status IN {RUN_OPEN} GROUP BY product_id", (o["id"],)):
            making[r["product_id"]] = r["n"]
        view_lines = [{**ln, "missing": missing.get(ln["product_id"], 0), "in_production": making.get(ln["product_id"], 0),
                       "total": round(ln["qty"] * ln["unit_price"], 2)} for ln in lines]
        state = o["status"]
        if state == "open":
            state = "ready" if not missing else "waiting"
        return {
            **o,
            "lines": view_lines,
            "units": sum(ln["qty"] for ln in lines),
            "total": round(sum(ln["qty"] * ln["unit_price"] for ln in lines), 2),
            "missing_units": sum(missing.values()),
            "state": state,  # waiting | ready | packed | shipped | cancelled
        }

    def orders(self, status: str | None = None) -> list[dict]:
        where, params = "", []
        if status == "active":
            where = "WHERE status IN ('open', 'packed')"
        elif status:
            where, params = "WHERE status = ?", [status]
        rows = self.db.query(f"SELECT * FROM business_orders {where} ORDER BY "
                             "CASE status WHEN 'open' THEN 0 WHEN 'packed' THEN 1 ELSE 2 END, "
                             "CASE WHEN status IN ('open','packed') THEN COALESCE(due_date, '9999') END, "
                             "CASE WHEN status IN ('open','packed') THEN created_at END, created_at DESC", params)
        alloc = self._allocation()
        out = [self._order_view(o, alloc) for o in rows]
        if status in ("ready", "waiting"):
            out = [o for o in out if o["state"] == status]
        return out

    def order(self, oid: int) -> dict:
        o = self._order_view(self._get_order(oid), self._allocation())
        o["packages"] = [{**p, "contents": json.loads(p["contents"])} for p in self.db.query(
            "SELECT * FROM business_packages WHERE order_id = ? ORDER BY id", (oid,))]
        o["runs"] = [r for r in self.runs() if r["order_id"] == oid]
        return o

    def produce_for_order(self, oid: int, send_to_queue: bool = False) -> list[dict]:
        """Start production runs for whatever an open order is missing (whole plates)."""
        o = self.order(oid)
        if o["status"] != "open":
            raise BusinessError(tr("The order isn't open"))
        made = []
        for ln in o["lines"]:
            short = ln["missing"] - ln["in_production"]
            if short <= 0:
                continue
            upp = max(1, ln["units_per_plate"])
            target = math.ceil(short / upp) * upp
            made.append(self.add_run(ln["product_id"], target, due_date=o["due_date"], order_id=oid,
                                     note=f"Ordre {o['number']}", send_to_queue=send_to_queue and self.queue is not None))
        if not made:
            raise BusinessError(tr("Nothing is missing, or it's already in production"))
        return made

    # ---- boxes and packing -------------------------------------------
    BOX_FIELDS = ("name", "length_mm", "width_mm", "height_mm", "max_weight_g", "box_weight_g", "cost", "stock", "archived")

    def boxes(self, include_archived=False) -> list[dict]:
        rows = self.db.query("SELECT * FROM business_boxes " + ("" if include_archived else "WHERE archived = 0 ")
                             + "ORDER BY length_mm * width_mm * height_mm")
        for b in rows:
            b["archived"] = bool(b["archived"])
            b["volume_l"] = round(b["length_mm"] * b["width_mm"] * b["height_mm"] / 1e6, 2)
        return rows

    def _check_box(self, f: dict):
        if "name" in f and not str(f["name"]).strip():
            raise BusinessError(tr("The box needs a name"), 400)
        for k in ("length_mm", "width_mm", "height_mm"):
            if k in f and (f[k] is None or f[k] <= 0):
                raise BusinessError(tr("Enter the box's inside size in mm"), 400)

    def add_box(self, **f) -> dict:
        f = {k: v for k, v in f.items() if k in self.BOX_FIELDS}
        self._check_box({"length_mm": 0, "width_mm": 0, "height_mm": 0, **f})
        f["archived"] = int(bool(f.get("archived", False)))
        bid = self.db.execute(f"INSERT INTO business_boxes ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})",
                              tuple(f.values()))
        self.changed()
        return next(b for b in self.boxes(True) if b["id"] == bid)

    def update_box(self, bid: int, **f) -> dict:
        if not self.db.one("SELECT 1 FROM business_boxes WHERE id = ?", (bid,)):
            raise BusinessError(tr("Box not found"), 404)
        f = {k: v for k, v in f.items() if k in self.BOX_FIELDS}
        self._check_box(f)
        if "archived" in f:
            f["archived"] = int(bool(f["archived"]))
        if f:
            self.db.execute(f"UPDATE business_boxes SET {', '.join(f'{k} = ?' for k in f)} WHERE id = ?", (*f.values(), bid))
        self.changed()
        return next(b for b in self.boxes(True) if b["id"] == bid)

    def delete_box(self, bid: int):
        self.db.execute("DELETE FROM business_boxes WHERE id = ?", (bid,))
        self.changed()

    def _box_objs(self) -> list[packing.Box]:
        return [packing.Box(b["id"], b["name"], (b["length_mm"], b["width_mm"], b["height_mm"]), b["max_weight_g"],
                            b["box_weight_g"], b["cost"]) for b in self.boxes()]

    def box_plan(self, lines: list[dict]) -> dict:
        """lines: [{product_id, qty}] -> packing.plan result."""
        boxes = self._box_objs()
        if not boxes:
            raise BusinessError(tr("First create at least one box size under Shipping"))
        items = []
        for ln in lines:
            p = self._get_product(ln["product_id"])
            items.append((packing.Item(p["id"], p["name"], (p["length_mm"], p["width_mm"], p["height_mm"]), p["weight_g"]),
                          int(ln["qty"])))
        return packing.plan(items, boxes)

    def order_box_plan(self, oid: int) -> dict:
        o = self.order(oid)
        return self.box_plan([{"product_id": ln["product_id"], "qty": ln["qty"]} for ln in o["lines"]])

    def box_capacity(self, product_id: int) -> list[dict]:
        """How many units of a product each box holds."""
        p = self._get_product(product_id)
        dims = (p["length_mm"], p["width_mm"], p["height_mm"])
        out = []
        for b in self._box_objs():
            n = packing.grid_count(b.dims, dims)
            if p["weight_g"] > 0:
                n = min(n, int((b.max_weight_g - b.box_weight_g) // p["weight_g"]))
            out.append({"box_id": b.id, "box_name": b.name, "units": max(0, n)})
        return out

    def pack(self, oid: int, packages: list[dict] | None = None, force: bool = False) -> dict:
        """Mark an order packed: take its units off stock and record the packages."""
        o = self.order(oid)
        if o["status"] != "open":
            raise BusinessError(tr("The order is already packed or closed"))
        if o["missing_units"] and not force:
            raise BusinessError(tr("{n} pcs are missing in stock for the order", n=o['missing_units']))
        if packages is None:
            plan = self.box_plan([{"product_id": ln["product_id"], "qty": ln["qty"]} for ln in o["lines"]]) \
                if self.boxes() else {"packages": []}
            packages = plan["packages"]
        boxes = {b["id"]: b for b in self.boxes(True)}
        for ln in o["lines"]:
            self.move(ln["product_id"], -ln["qty"], "packed", order_id=oid)
        for pk in packages:
            b = boxes.get(pk.get("box_id"))
            self.db.execute("INSERT INTO business_packages (order_id, box_id, box_name, contents, weight_g, created_at) "
                            "VALUES (?,?,?,?,?,?)",
                            (oid, pk.get("box_id"), pk.get("box_name") or (b["name"] if b else ""),
                             json.dumps([{"product_id": c["product_id"], "qty": c["qty"]} for c in pk.get("contents", [])]),
                             pk.get("weight_g") or 0, _now()))
            if b and b["stock"] is not None:
                self.db.execute("UPDATE business_boxes SET stock = MAX(stock - 1, 0) WHERE id = ?", (b["id"],))
        self.db.execute("UPDATE business_orders SET status = 'packed', packed_at = ? WHERE id = ?", (_now(), oid))
        self.changed()
        return self.order(oid)

    def unpack(self, oid: int) -> dict:
        o = self.order(oid)
        if o["status"] != "packed":
            raise BusinessError(tr("The order isn't packed"))
        for ln in o["lines"]:
            self.move(ln["product_id"], ln["qty"], "unpacked", order_id=oid)
        for pk in o["packages"]:
            if pk["box_id"]:
                self.db.execute("UPDATE business_boxes SET stock = stock + 1 WHERE id = ? AND stock IS NOT NULL", (pk["box_id"],))
        self.db.execute("DELETE FROM business_packages WHERE order_id = ?", (oid,))
        self.db.execute("UPDATE business_orders SET status = 'open', packed_at = NULL WHERE id = ?", (oid,))
        self.changed()
        return self.order(oid)

    def ship(self, oid: int, carrier: str = "", tracking: str = "") -> dict:
        o = self._get_order(oid)
        if o["status"] != "packed":
            raise BusinessError(tr("Pack the order before shipping it"))
        self.db.execute("UPDATE business_orders SET status = 'shipped', shipped_at = ?, carrier = ?, tracking = ? WHERE id = ?",
                        (_now(), carrier.strip() or o["carrier"], tracking.strip() or o["tracking"], oid))
        self.changed()
        return self.order(oid)

    def cancel_order(self, oid: int) -> dict:
        o = self._get_order(oid)
        if o["status"] == "shipped":
            raise BusinessError(tr("The order has already been shipped"))
        if o["status"] == "packed":
            self.unpack(oid)
        self.db.execute("UPDATE business_orders SET status = 'cancelled' WHERE id = ?", (oid,))
        self.changed()
        return self.order(oid)

    def reopen_order(self, oid: int) -> dict:
        o = self._get_order(oid)
        if o["status"] != "cancelled":
            raise BusinessError(tr("Only cancelled orders can be reopened"))
        self.db.execute("UPDATE business_orders SET status = 'open' WHERE id = ?", (oid,))
        self.changed()
        return self.order(oid)

    # ---- overview ----------------------------------------------------
    def overview(self) -> dict:
        products = self.products()
        runs = self.runs("open")
        orders = self.orders("active")
        week = _now() - 7 * 86400
        q = self.db.one("SELECT COALESCE(SUM(good),0) AS good, COALESCE(SUM(scrap),0) AS scrap, "
                        "COALESCE(SUM(plates_ok),0) AS ok, COALESCE(SUM(plates_failed),0) AS failed FROM business_runs")
        produced_week = self.db.one("SELECT COALESCE(SUM(qty),0) AS n FROM business_stock_moves "
                                    "WHERE reason = 'produced' AND created_at >= ?", (week,))["n"]
        shipped_week = self.db.one("SELECT COUNT(*) AS n FROM business_orders WHERE status = 'shipped' AND shipped_at >= ?",
                                   (week,))["n"]
        today = time.strftime("%Y-%m-%d")
        return {
            "runs": runs,
            "low_stock": [p for p in products if p["low"]],
            "to_pack": [o for o in orders if o["state"] == "ready"],
            "waiting": [o for o in orders if o["state"] == "waiting"],
            "to_ship": [o for o in orders if o["state"] == "packed"],
            "late_orders": [o for o in orders if o["due_date"] and o["due_date"] < today],
            "stock_units": sum(p["on_hand"] for p in products),
            "stock_value": round(sum(max(0, p["on_hand"]) * p["price"] for p in products), 2),
            "produced_week": produced_week,
            "shipped_week": shipped_week,
            "scrap_pct": round(100 * q["scrap"] / (q["good"] + q["scrap"]), 1) if q["good"] + q["scrap"] else 0,
            "fail_pct": round(100 * q["failed"] / (q["ok"] + q["failed"]), 1) if q["ok"] + q["failed"] else 0,
            "queue_available": self.queue is not None,
        }
