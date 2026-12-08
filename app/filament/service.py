"""Filament stock and filament use per print.

Spools move through states: sealed -> opened -> (drying -> dried) -> loaded -> ... -> empty.
When a print ends, the grams it used (read from the sliced file, or from the drop in Bambu AMS
remain %) are taken off the spools that sit in that printer, and the cost is stored per print.
"""
from __future__ import annotations

import json
import logging
import math
import time

from ..db import Database
from ..prefs import Prefs
from ..settings import is_enabled
from . import filemeta, materials
from .catalog import Catalog, clean_hexes
from ..i18n import tr

log = logging.getLogger(__name__)

STATES = ("sealed", "opened", "drying", "dried", "loaded", "empty")
IN_STOCK = ("sealed", "opened", "drying", "dried")
EXTERNAL_SLOT = 254  # Bambu: spool on the external holder

DEFAULTS = {
    "low_g": 150,                  # warn when a loaded spool has less than this left
    "default_price_per_kg": 180.0,  # used for prints without a known spool
    "currency": "kr",
    "kwh_price": 2.5,              # electricity per kWh
    "printer_watts": 120,          # average power of a printer while printing
    "imported_spoolman": [],       # Spoolman spool ids already brought over (transfer.import_spoolman)
    "fields": [],                  # the owner's own fields on spools and filament types (catalog.save_fields)
    "places": None,                # storage places (shelves, dry boxes) on; None = off unless places are already in use
}

SPOOL_FIELDS = ("brand", "material", "color_name", "color_hex", "diameter", "net_weight_g", "empty_spool_g",
                "remaining_g", "price", "state", "location", "note", "filament_id", "color_hexes", "lot_nr")
IDENTITY = ("brand", "material", "color_name", "diameter")  # changing these makes the spool another filament type
LIVE_BROADCAST_S = 10  # usage reported live (Klipper) refreshes the browsers at most this often

PENDING_MAX_AGE = 600  # a file sent to a printer counts for a job that starts within 10 minutes


def hex_to_rgb(h: str | None) -> tuple[int, int, int] | None:
    if not h:
        return None
    h = h.strip().lstrip("#")
    if len(h) >= 6:
        try:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return None
    return None


def color_distance(a: str | None, b: str | None) -> float:
    ra, rb = hex_to_rgb(a), hex_to_rgb(b)
    if ra is None or rb is None:
        return 0.0  # unknown colour: don't block a match on it
    return sum((x - y) ** 2 for x, y in zip(ra, rb)) ** 0.5


COLOR_TOLERANCE = 90.0


def same_material(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return True
    ma, mb = materials.get(a), materials.get(b)
    if ma.name and mb.name:
        return ma.name == mb.name
    return a.strip().upper() == b.strip().upper()


def slot_label(slot: int | None, kind: str | None) -> str:
    if slot is None:
        return ""
    if slot == EXTERNAL_SLOT:
        return "Ekstern"
    if kind == "bambu":
        return f"AMS {slot // 4 + 1}-{slot % 4 + 1}"
    return tr("Tool {n}", n=slot + 1)


class FilamentService:
    def __init__(self, db: Database, manager):
        self.db = db
        self.manager = manager
        self.prefs = Prefs(db, "filament", DEFAULTS)
        self._pending: dict[int, tuple[float, dict]] = {}
        self._ams_start: dict[int, dict] = {}
        self._live: dict[tuple[int, int], float] = {}  # (job_id, spool_id) -> grams reported live during that print
        self._last_live_broadcast = 0.0
        self.listeners: list = []  # fn(event, spool_id): "added" | "updated" | "deleted" (the Spoolman-style websocket)
        self.catalog = Catalog(db, self.prefs, self._changed)
        self.catalog.backfill()

    # ---- spools ------------------------------------------------------
    def _view(self, s: dict, now: float | None = None, products: dict | None = None) -> dict:
        now = now or time.time()
        mat = materials.get(s["material"])
        s = dict(s)
        s["price_per_g"] = (s["price"] / s["net_weight_g"]) if s["price"] and s["net_weight_g"] else None
        s["percent"] = round(100 * s["remaining_g"] / s["net_weight_g"]) if s["net_weight_g"] else None
        s["drying_left_s"] = max(0, int(s["dry_until"] - now)) if s["state"] == "drying" and s["dry_until"] else None
        last_dry = s["dried_at"] or s["opened_at"]
        s["dry_days"] = mat.dry_days
        s["days_open"] = round((now - last_dry) / 86400, 1) if last_dry else None
        s["needs_drying"] = bool(s["state"] in ("opened", "dried", "loaded") and last_dry
                                 and now - last_dry > mat.dry_days * 86400)
        s["dry_temp_default"], s["dry_hours_default"] = mat.dry_temp, mat.dry_hours
        s["printer_name"] = None
        s["slot_label"] = ""
        if s["printer_id"]:
            p = self.db.get_printer(s["printer_id"])
            if p:
                s["printer_name"] = p["name"]
                s["slot_label"] = slot_label(s["slot"], p["kind"])
        rt = getattr(self.manager, "printers", {}).get(s["printer_id"]) if s["printer_id"] else None
        s["in_print"] = bool(rt is not None and getattr(rt, "open_job_id", None) is not None)
        s["low"] = s["state"] != "empty" and s["remaining_g"] < self.prefs.get("low_g")
        try:
            s["extra"] = json.loads(s.get("extra") or "{}")
        except ValueError:
            s["extra"] = {}
        s["color_hexes"] = [h for h in (s.get("color_hexes") or "").split(",") if h]
        p = (products or {}).get(s["filament_id"]) if products is not None else (
            self.catalog.product(s["filament_id"]) if s.get("filament_id") else None)
        s["density"] = (p and p["density"]) or mat.density
        s["multi_color"] = (p and p["multi_color"]) or ""
        for k in ("extruder_temp", "bed_temp", "article_nr"):
            s[k] = p[k] if p else None
        s["filament_name"] = (p and p["name"]) or ""
        s["used_g"] = round(max(0.0, s["net_weight_g"] - s["remaining_g"]), 1)
        s["remaining_m"] = round(self.grams_to_m(s["remaining_g"], s["density"], s["diameter"]), 1)
        s["used_m"] = round(self.grams_to_m(s["used_g"], s["density"], s["diameter"]), 1)
        return s

    @staticmethod
    def grams_to_m(grams: float, density: float, diameter: float) -> float:
        area = math.pi * ((diameter or 1.75) / 2) ** 2   # mm2
        return grams / (density or 1.24) / area           # g / (g/cm3) = cm3; *1000 mm3 / mm2 = mm; /1000 = m

    @staticmethod
    def m_to_grams(meters: float, density: float, diameter: float) -> float:
        return meters * math.pi * ((diameter or 1.75) / 2) ** 2 * (density or 1.24)

    def settings(self) -> dict:
        s = self.prefs.all()
        if s["places"] is None:  # one shared stock by default; an install that already has places keeps them
            s["places"] = bool(self.db.one("SELECT 1 FROM filament_locations") or self.db.one(
                "SELECT 1 FROM filament_spools WHERE location != '' AND state != 'empty'"))
        return s

    def list_spools(self, include_empty: bool = False, only_empty: bool = False) -> list[dict]:
        where = "WHERE state = 'empty'" if only_empty else "" if include_empty else "WHERE state != 'empty'"
        now = time.time()
        rows = self.db.query(f"SELECT * FROM filament_spools {where} ORDER BY material, color_name, remaining_g")
        products = {p["id"]: p for p in self.db.query("SELECT * FROM filament_products")}
        return [self._view(r, now, products) for r in rows]

    def get(self, sid: int) -> dict | None:
        r = self.db.one("SELECT * FROM filament_spools WHERE id = ?", (sid,))
        return self._view(r) if r else None

    def _row(self, sid: int) -> dict:
        r = self.db.one("SELECT * FROM filament_spools WHERE id = ?", (sid,))
        if not r:
            raise LookupError(tr("Spool not found"))
        return r

    def add(self, data: dict, count: int = 1) -> list[int]:
        data = dict(data)
        if data.get("filament_id"):
            # a spool of a known filament type: the type fills in what the form left out
            given = {k: v for k, v in data.items() if v not in (None, "", 0) or k == "remaining_g"}
            data = {**self.catalog.spool_defaults(data["filament_id"]), **given}
        if "color_hexes" in data:
            data["color_hexes"] = clean_hexes(data["color_hexes"])
        fields = {k: data[k] for k in SPOOL_FIELDS if k in data and data[k] is not None}
        if not fields.get("filament_id"):
            fields["filament_id"] = self.catalog.product_for_spool(fields)
        if data.get("extra"):
            fields["extra"] = json.dumps(self.catalog.clean_extra("spool", data["extra"]))
        fields.setdefault("remaining_g", fields.get("net_weight_g", 1000))
        if "location" in fields:  # a new place typed on the spool joins the list of places
            fields["location"] = self.catalog.ensure_location(fields["location"])
        state = fields.get("state", "sealed")
        now = time.time()
        if state in ("loaded", "drying"):
            fields["state"] = state = "opened"
        if state != "sealed":
            fields["opened_at"] = now
        if state == "dried":
            fields["dried_at"] = now
        cols = list(fields) + ["created_at"]
        ids = []
        for _ in range(max(1, count)):
            ids.append(self.db.execute(
                f"INSERT INTO filament_spools ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                (*fields.values(), now)))
        self._changed()
        for i in ids:
            self._notify("added", i)
        return ids

    def update(self, sid: int, data: dict):
        row = self._row(sid)
        data = dict(data)
        if data.get("filament_id") and data["filament_id"] != row["filament_id"]:
            # moved to another filament type: take its brand/material/colour
            d = self.catalog.spool_defaults(data["filament_id"])
            data.update({k: d[k] for k in ("brand", "material", "color_name", "color_hex", "color_hexes", "diameter")})
        elif any(k in data and data[k] is not None and data[k] != row[k] for k in IDENTITY):
            merged = {**row, **{k: v for k, v in data.items() if v is not None}}
            data["filament_id"] = self.catalog.product_for_spool(merged)
        if "color_hexes" in data and data["color_hexes"] is not None:
            data["color_hexes"] = clean_hexes(data["color_hexes"])
        fields = {k: data[k] for k in SPOOL_FIELDS if k in data and data[k] is not None and k != "state"}
        if data.get("extra") is not None:
            fields["extra"] = json.dumps(self.catalog.clean_extra("spool", data["extra"]))
        if "location" in fields:
            fields["location"] = self.catalog.ensure_location(fields["location"])
        if fields:
            cols = ", ".join(f"{k} = ?" for k in fields)
            self.db.execute(f"UPDATE filament_spools SET {cols} WHERE id = ?", (*fields.values(), sid))
        if "state" in data and data["state"] and data["state"] != row["state"]:
            self.set_state(sid, data["state"])
        self._changed()
        self._notify("updated", sid)

    def set_state(self, sid: int, state: str):
        if state not in STATES:
            raise ValueError(tr("Unknown state"))
        row = self._row(sid)
        now = time.time()
        f: dict = {"state": state}
        if state == "loaded" and not row["printer_id"]:
            raise ValueError(tr("Choose which printer the spool is in"))
        if state != "loaded":
            f.update(printer_id=None, slot=None)
        if state != "drying":
            f.update(dry_until=None)
        if state != "sealed" and not row["opened_at"]:
            f["opened_at"] = now
        if state == "sealed":
            f.update(opened_at=None, dried_at=None)
        if state == "dried":
            f["dried_at"] = now
        if state == "empty":
            f.update(emptied_at=now, remaining_g=0)
        self._set(sid, **f)

    def _set(self, sid: int, **f):
        cols = ", ".join(f"{k} = ?" for k in f)
        self.db.execute(f"UPDATE filament_spools SET {cols} WHERE id = ?", (*f.values(), sid))
        self._changed()
        self._notify("updated", sid)

    def remove(self, sid: int, how: str = "auto") -> dict:
        """Take a spool away. "auto" (what the app uses): a spool that was used in prints is kept as empty,
        so statistics and usage stay; one that never was is deleted. "used" always keeps it, "mistake" always
        deletes it. A spool in a printer comes out of the printer, but not while that printer is printing
        with it (the usage of the print would be lost)."""
        if how not in ("auto", "used", "mistake"):
            raise ValueError(tr("Choose why the spool goes"))
        row = self._row(sid)
        if self._view(row)["in_print"]:
            raise ValueError(tr("The printer is printing with this spool. Remove it when the print is done."))
        if how == "auto":
            used = self.db.one("SELECT 1 AS x FROM filament_usage WHERE spool_id = ? LIMIT 1", (sid,))
            how = "used" if used or row["first_used_at"] else "mistake"
        if how == "used":
            self.set_state(sid, "empty")
        else:
            self.delete(sid)
        return {"printer_id": row["printer_id"], "slot": row["slot"], "kept": how == "used"}

    def delete(self, sid: int):
        self.db.execute("DELETE FROM filament_spools WHERE id = ?", (sid,))
        self._changed()
        self._notify("deleted", sid)

    def _notify(self, event: str, sid: int):
        for fn in list(self.listeners):
            try:
                fn(event, sid)
            except Exception:  # noqa: BLE001
                log.exception("filament listener failed")

    def restore(self, sid: int):
        """An empty spool back in stock (it was marked empty by mistake)."""
        row = self._row(sid)
        if row["state"] != "empty":
            return
        left = row["remaining_g"] or 0
        self._set(sid, state="opened", emptied_at=None, remaining_g=left)

    # ---- usage reported from outside (Klipper/Moonraker, OctoPrint, scripts) -------------
    def use(self, sid: int, grams: float | None = None, length_mm: float | None = None) -> float:
        """Take filament off a spool right now. Usage reported this way during a print replaces the
        estimate from the file for that spool when the print ends (no double counting)."""
        row = self._row(sid)
        s = self._view(row)
        if grams is None:
            grams = self.m_to_grams((length_mm or 0) / 1000, s["density"], s["diameter"])
        grams = float(grams)
        now = time.time()
        left = max(0.0, row["remaining_g"] - grams)
        f = {"remaining_g": round(left, 2), "last_used_at": now}
        if not row["first_used_at"] and grams > 0:
            f["first_used_at"] = now
        if row["state"] == "sealed" and grams > 0:
            f["state"], f["opened_at"] = "opened", now
        cols = ", ".join(f"{k} = ?" for k in f)
        self.db.execute(f"UPDATE filament_spools SET {cols} WHERE id = ?", (*f.values(), sid))
        rt = getattr(self.manager, "printers", {}).get(row["printer_id"]) if row["printer_id"] else None
        if rt is not None and rt.open_job_id is not None:
            key = (rt.open_job_id, sid)
            self._live[key] = self._live.get(key, 0.0) + grams
        low_g = self.prefs.get("low_g")
        if row["printer_id"] and left < low_g <= row["remaining_g"]:
            p = self.db.get_printer(row["printer_id"])
            self.manager.events.emit("filament_low", row["printer_id"], {
                "spool_id": sid, "label": self.label(row), "remaining_g": round(left),
                "slot_label": slot_label(row["slot"], p["kind"] if p else None)})
        self._notify("updated", sid)
        if now - self._last_live_broadcast > LIVE_BROADCAST_S:
            self._last_live_broadcast = now
            self._changed()
        return left

    def history(self, sid: int, limit: int = 30) -> list[dict]:
        """The prints a spool was used in, newest first."""
        return self.db.query(
            "SELECT u.job_id, u.grams, u.cost, u.source, j.name, j.started_at, j.ended_at, j.outcome, p.name AS printer_name "
            "FROM filament_usage u JOIN print_jobs j ON j.id = u.job_id LEFT JOIN printers p ON p.id = j.printer_id "
            "WHERE u.spool_id = ? ORDER BY j.started_at DESC LIMIT ?", (sid, limit))

    def load(self, sid: int, printer_id: int, slot: int | None):
        self._row(sid)
        if not self.db.get_printer(printer_id):
            raise LookupError(tr("Printer not found"))
        slot = 0 if slot is None else int(slot)
        # whatever sat in that slot comes out
        for other in self.db.query("SELECT id FROM filament_spools WHERE printer_id = ? AND slot = ? AND id != ?",
                                   (printer_id, slot, sid)):
            self._set(other["id"], state="opened", printer_id=None, slot=None)
        now = time.time()
        row = self._row(sid)
        self._set(sid, state="loaded", printer_id=printer_id, slot=slot, dry_until=None,
                  opened_at=row["opened_at"] or now)

    def unload(self, sid: int, location: str | None = None):
        row = self._row(sid)
        f = {"state": "opened" if row["remaining_g"] > 0 else "empty", "printer_id": None, "slot": None}
        if location is not None:
            f["location"] = self.catalog.ensure_location(location)
        self._set(sid, **f)

    def start_drying(self, sid: int, hours: float | None = None, temp: int | None = None):
        row = self._row(sid)
        if row["state"] == "empty":
            raise ValueError(tr("The spool is empty"))
        mat = materials.get(row["material"])
        hours = hours or mat.dry_hours
        now = time.time()
        self._set(sid, state="drying", printer_id=None, slot=None, dry_until=now + hours * 3600,
                  dry_temp=temp or mat.dry_temp, opened_at=row["opened_at"] or now)

    def finish_drying(self, sid: int, notify: bool = False):
        row = self._row(sid)
        self._set(sid, state="dried", dried_at=time.time(), dry_until=None)
        if notify:
            self.manager.events.emit("drying_done", 0, {"spool_id": sid, "label": self.label(row)})

    def weigh(self, sid: int, gross_g: float):
        row = self._row(sid)
        remaining = max(0.0, float(gross_g) - row["empty_spool_g"])
        self._set(sid, remaining_g=round(remaining, 1))
        return remaining

    def tick(self):
        """Called every half minute: ends drying runs whose time is up."""
        fdb = getattr(self, "filament_db", None)
        if fdb is not None:
            fdb.forget_if_idle()
        if not self.enabled():
            return
        for r in self.db.query("SELECT * FROM filament_spools WHERE state = 'drying' AND dry_until <= ?", (time.time(),)):
            self.finish_drying(r["id"], notify=True)

    @staticmethod
    def label(s: dict) -> str:
        mat, color = s.get("material") or "", s.get("color_name") or ""
        if mat and mat.lower() in color.lower():
            mat = ""  # "PLA Basic Jade White" already says PLA
        return " ".join(x for x in (s.get("brand"), mat, color) if x) + f" (#{s['id']})"

    def _changed(self):
        if hasattr(self.manager, "broadcast"):
            self.manager.broadcast({"type": "filament.update"})

    # ---- stock overview ---------------------------------------------
    def stock(self) -> list[dict]:
        """Spools grouped by material + colour, with counts per state and reorder targets."""
        targets = {(t["material"].upper(), t["color_name"].lower()): t for t in self.db.query("SELECT * FROM filament_targets")}
        groups: dict[tuple, dict] = {}
        for s in self.list_spools():
            key = (s["material"].upper(), s["color_name"].lower())
            g = groups.setdefault(key, {
                "material": s["material"], "color_name": s["color_name"], "color_hex": s["color_hex"],
                "counts": {st: 0 for st in STATES if st != "empty"}, "spools": 0, "grams": 0.0, "value": 0.0,
                "needs_drying": 0, "low": 0})
            g["counts"][s["state"]] += 1
            g["spools"] += 1
            g["grams"] += s["remaining_g"]
            g["value"] += (s["price_per_g"] or 0) * s["remaining_g"]
            g["needs_drying"] += int(s["needs_drying"])
            g["low"] += int(s["low"])
        for key, t in targets.items():
            if key not in groups:
                groups[key] = {"material": t["material"], "color_name": t["color_name"], "color_hex": "#888888",
                               "counts": {st: 0 for st in STATES if st != "empty"}, "spools": 0, "grams": 0.0,
                               "value": 0.0, "needs_drying": 0, "low": 0}
        out = []
        for key, g in groups.items():
            t = targets.get(key)
            g["min_spools"] = t["min_spools"] if t else 0
            g["target_id"] = t["id"] if t else None
            spare = g["spools"] - g["counts"]["loaded"]
            g["spare"] = spare
            g["to_buy"] = max(0, g["min_spools"] - spare)
            g["grams"] = round(g["grams"])
            g["value"] = round(g["value"], 2)
            out.append(g)
        out.sort(key=lambda g: (g["material"].upper(), g["color_name"].lower()))
        return out

    def set_target(self, material: str, color_name: str, min_spools: int):
        if min_spools <= 0:
            self.db.execute("DELETE FROM filament_targets WHERE upper(material) = upper(?) AND lower(color_name) = lower(?)",
                            (material, color_name))
        else:
            self.db.execute("INSERT INTO filament_targets (material, color_name, min_spools) VALUES (?,?,?) "
                            "ON CONFLICT(material, color_name) DO UPDATE SET min_spools = excluded.min_spools",
                            (material, color_name, min_spools))
        self._changed()

    def summary(self) -> dict:
        spools = self.list_spools()
        return {
            "spools": len(spools),
            "grams": round(sum(s["remaining_g"] for s in spools)),
            "value": round(sum((s["price_per_g"] or 0) * s["remaining_g"] for s in spools), 2),
            "loaded": sum(1 for s in spools if s["state"] == "loaded"),
            "drying": sum(1 for s in spools if s["state"] == "drying"),
            "needs_drying": sum(1 for s in spools if s["needs_drying"]),
            "to_fetch": len(self.to_fetch()),
            "to_buy": sum(g["to_buy"] for g in self.stock()),
        }

    # ---- rolls to bring ---------------------------------------------
    def replacement_for(self, spool: dict, exclude: set[int] = frozenset()) -> dict | None:
        low_g = self.prefs.get("low_g")
        order = {"dried": 0, "opened": 1, "sealed": 2, "drying": 3}
        cands = [s for s in self.list_spools() if s["state"] in IN_STOCK and s["id"] != spool["id"]
                 and s["id"] not in exclude and s["remaining_g"] >= low_g
                 and same_material(s["material"], spool["material"])
                 and (s["color_name"].lower() == spool["color_name"].lower() if s["color_name"] and spool["color_name"]
                      else color_distance(s["color_hex"], spool["color_hex"]) < COLOR_TOLERANCE)]
        if not cands:
            return None
        # dried first, then opened (use up open spools before opening new), then sealed; skip ones that need drying
        cands.sort(key=lambda s: (s["needs_drying"], order[s["state"]], s["remaining_g"] if s["state"] != "sealed" else 0))
        return cands[0]

    def to_fetch(self) -> list[dict]:
        """Spools to bring to the printers: loaded spools that are low, or will run out during the
        current print, each with the best replacement from stock."""
        low_g = self.prefs.get("low_g")
        out, taken = [], set()
        loaded = [s for s in self.list_spools() if s["state"] == "loaded"]
        need_now = self._needed_by_running_jobs()
        for s in sorted(loaded, key=lambda s: s["remaining_g"]):
            need = need_now.get((s["printer_id"], s["slot"]))
            runs_out = need is not None and need > s["remaining_g"]
            if s["remaining_g"] >= low_g and not runs_out:
                continue
            rep = self.replacement_for(s, taken)
            if rep:
                taken.add(rep["id"])
            out.append({
                "reason": "runs_out" if runs_out else ("empty" if s["remaining_g"] <= 5 else "low"),
                "printer_id": s["printer_id"], "printer_name": s["printer_name"], "slot": s["slot"],
                "slot_label": s["slot_label"], "spool": s, "needed_g": round(need) if need is not None else None,
                "replacement": rep,
            })
        return out

    def _needed_by_running_jobs(self) -> dict[tuple, float]:
        """Grams still needed per (printer, slot) by prints that are running now."""
        out: dict[tuple, float] = {}
        rts = getattr(self.manager, "printers", {})
        for pid, rt in rts.items():
            if rt.open_job_id is None:
                continue
            meta = self.job_meta(rt.open_job_id)
            if not meta or not meta.get("est_grams"):
                continue
            frac_left = 1 - (rt.state.progress or 0) / 100
            for spool, grams in self._assign(pid, meta, meta["est_grams"]):
                if spool:
                    key = (pid, spool["slot"])
                    out[key] = out.get(key, 0) + grams * frac_left
        return out

    # ---- matcher for the print queue ---------------------------------
    def match(self, printer: dict, file: dict) -> tuple[bool, str | None]:
        """Can this printer print this file with the filament it has loaded? Used by the queue."""
        if not self.enabled():
            return True, None
        pid = printer.get("id")
        loaded = [s for s in self.list_spools() if s["state"] == "loaded" and s["printer_id"] == pid]
        avail = [{"material": s["material"], "color_hex": s["color_hex"], "remaining_g": s["remaining_g"],
                  "name": f"{s['material']} {s['color_name']}".strip()} for s in loaded]
        if not avail:
            ams = ((printer.get("state") or {}).get("extra") or {}).get("ams") or []
            for a in ams:
                rem = a.get("remain")
                avail.append({"material": a.get("type"), "color_hex": a.get("color"), "remaining_g": None
                              if rem is None or rem < 0 else rem * 10, "name": a.get("type") or ""})
        if not avail:
            return True, None  # nothing known about this printer's filament: don't block
        ftype = file.get("filament_type")
        colors = [c for c in (file.get("colors") or []) if c] or [None]
        grams = file.get("filament_g")
        for c in colors:
            fits = [a for a in avail if same_material(a["material"], ftype) and
                    (c is None or color_distance(a["color_hex"], c) < COLOR_TOLERANCE)]
            if not fits:
                what = " ".join(x for x in (ftype, c) if x)
                return False, tr("The printer doesn't have {what} loaded", what=what or tr("the right filament"))
            if grams and len(colors) == 1:
                known = [a["remaining_g"] for a in fits if a["remaining_g"] is not None]
                if known and max(known) < grams:
                    return False, tr("Not enough filament: {left} g left, the print needs {need} g", left=round(max(known)), need=round(grams))
        return True, None

    # ---- print jobs -------------------------------------------------
    def job_meta(self, job_id: int) -> dict | None:
        r = self.db.one("SELECT * FROM filament_job_meta WHERE job_id = ?", (job_id,))
        if not r:
            return None
        for k in ("est_grams", "colors", "slots", "ams_start"):
            r[k] = json.loads(r[k]) if r[k] else None
        return r

    def _save_meta(self, job_id: int, filename: str | None, meta: dict):
        self.db.execute(
            "INSERT INTO filament_job_meta (job_id, filename, est_grams, est_time_s, material, colors, slots) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET filename=excluded.filename, "
            "est_grams=excluded.est_grams, est_time_s=excluded.est_time_s, material=excluded.material, "
            "colors=excluded.colors, slots=excluded.slots",
            (job_id, filename, json.dumps(meta.get("grams")) if meta.get("grams") else None, meta.get("time_s"),
             meta.get("material"), json.dumps(meta.get("colors")) if meta.get("colors") else None,
             json.dumps(meta.get("slots")) if meta.get("slots") is not None else None))

    def enabled(self) -> bool:
        return is_enabled(self.db, "filament")

    def on_event(self, event: str, pid: int, data: dict):
        if not self.enabled():
            return
        if event == "print_sent":
            self._on_print_sent(pid, data)
        elif event == "job_started":
            self._on_job_started(pid, data)
        elif event == "job_finished":
            self._on_job_finished(pid, data)

    def _on_print_sent(self, pid: int, data: dict):
        path = data.get("path")
        meta = filemeta.parse_file(path, data.get("options")) if path else {}
        opts = data.get("options") or {}
        if opts.get("ams_mapping") and meta.get("grams"):
            mapping = list(opts["ams_mapping"])
            meta["slots"] = [mapping[i] if i < len(mapping) else None for i in range(len(meta["grams"]))]
        if opts.get("use_ams") is False:
            meta["slots"] = [EXTERNAL_SLOT] * len(meta.get("grams") or [0])
        filename = data.get("filename")
        rt = getattr(self.manager, "printers", {}).get(pid)
        job_id = rt.open_job_id if rt else None
        if job_id is not None:
            job = self.db.one("SELECT started_at FROM print_jobs WHERE id = ?", (job_id,))
            if job and time.time() - job["started_at"] < 120 and not self.job_meta(job_id):
                self._save_meta(job_id, filename, meta)
                return
        self._pending[pid] = (time.time(), {**meta, "filename": filename})

    def _on_job_started(self, pid: int, data: dict):
        job_id = data.get("job_id")
        pend = self._pending.pop(pid, None)
        if pend and time.time() - pend[0] < PENDING_MAX_AGE and job_id is not None:
            self._save_meta(job_id, pend[1].get("filename"), pend[1])
        rt = getattr(self.manager, "printers", {}).get(pid)
        ams = (rt.state.extra or {}).get("ams") if rt else None
        if ams and job_id is not None:
            snap = {str(a["unit"] * 4 + a["slot"]): a.get("remain") for a in ams}
            self._ams_start[job_id] = snap
            if not self.db.one("SELECT 1 FROM filament_job_meta WHERE job_id = ?", (job_id,)):
                self.db.execute("INSERT INTO filament_job_meta (job_id, filename) VALUES (?, ?)", (job_id, data.get("name")))
            self.db.execute("UPDATE filament_job_meta SET ams_start = ? WHERE job_id = ?", (json.dumps(snap), job_id))
        self._changed()

    def _loaded(self, pid: int) -> list[dict]:
        return self.db.query("SELECT * FROM filament_spools WHERE printer_id = ? AND state = 'loaded' ORDER BY slot", (pid,))

    def _assign(self, pid: int, meta: dict, grams: list[float]) -> list[tuple[dict | None, float]]:
        """Which loaded spool each filament of the file came from."""
        loaded = self._loaded(pid)
        by_slot = {s["slot"]: s for s in loaded}
        slots = meta.get("slots") or []
        colors = meta.get("colors") or []
        out = []
        for i, g in enumerate(grams):
            spool = None
            if i < len(slots) and slots[i] is not None:
                spool = by_slot.get(slots[i])
            if spool is None and len(loaded) == 1 and len(grams) == 1:
                spool = loaded[0]
            if spool is None and loaded:
                color = colors[i] if i < len(colors) else None
                cands = [s for s in loaded if same_material(s["material"], meta.get("material"))]
                if color:
                    cands.sort(key=lambda s: color_distance(s["color_hex"], color))
                    if cands and color_distance(cands[0]["color_hex"], color) >= COLOR_TOLERANCE:
                        cands = []
                if len(cands) == 1 or (cands and color):
                    spool = cands[0]
            out.append((spool, g))
        return out

    def _on_job_finished(self, pid: int, data: dict):
        job_id = data.get("job_id")
        if job_id is None:
            return
        meta = self.job_meta(job_id) or {}
        meta["job_id"] = job_id
        rt = getattr(self.manager, "printers", {}).get(pid)
        outcome = data.get("outcome")
        job = self.db.one("SELECT * FROM print_jobs WHERE id = ?", (job_id,))
        fraction = 1.0
        if outcome != "success":
            prog = rt.state.progress if rt else None
            if prog is not None:
                fraction = max(0.0, min(1.0, prog / 100))
            elif meta.get("est_time_s") and job:
                fraction = max(0.0, min(1.0, ((job["ended_at"] or time.time()) - job["started_at"]) / meta["est_time_s"]))
            else:
                fraction = 0.0
        items: list[tuple[dict | None, float, str, str, str]] = []  # spool, grams, source, material, color
        if meta.get("est_grams"):
            colors = meta.get("colors") or []
            for i, (spool, g) in enumerate(self._assign(pid, meta, meta["est_grams"])):
                items.append((spool, g * fraction, "file", meta.get("material") or "",
                              colors[i] if i < len(colors) else ""))
        else:
            start = meta.get("ams_start") or self._ams_start.get(job_id)
            ams = (rt.state.extra or {}).get("ams") if rt else None
            if start and ams:
                by_slot = {s["slot"]: s for s in self._loaded(pid)}
                for a in ams:
                    key = str(a["unit"] * 4 + a["slot"])
                    before, after = start.get(key), a.get("remain")
                    if before is None or after is None or before < 0 or after < 0 or after >= before:
                        continue
                    spool = by_slot.get(int(key))
                    weight = spool["net_weight_g"] if spool else 1000
                    items.append((spool, (before - after) / 100 * weight, "ams", a.get("type") or "", a.get("color") or ""))
        self._ams_start.pop(job_id, None)
        # spools whose use was reported live (Klipper/Moonraker): that is what was really used, and it is
        # already taken off the spool, so the estimate is not taken off again
        live = {sid: g for (jid, sid), g in list(self._live.items()) if jid == job_id}
        for key in [k for k in self._live if k[0] == job_id]:
            self._live.pop(key)
        if live:
            items = [it for it in items if not (it[0] and it[0]["id"] in live)]
            for sid, g in live.items():
                sp = self.db.one("SELECT * FROM filament_spools WHERE id = ?", (sid,))
                if sp:
                    items.append((sp, g, "live", sp["material"], sp["color_hex"]))
        default_ppg = self.prefs.get("default_price_per_kg") / 1000
        low_g = self.prefs.get("low_g")
        now = time.time()
        for spool, g, source, mat, color in items:
            if g <= 0:
                continue
            ppg = (spool["price"] / spool["net_weight_g"]) if spool and spool["price"] and spool["net_weight_g"] else default_ppg
            self.db.execute(
                "INSERT INTO filament_usage (job_id, spool_id, material, color_hex, grams, cost, source) VALUES (?,?,?,?,?,?,?)",
                (job_id, spool["id"] if spool else None, spool["material"] if spool else mat,
                 spool["color_hex"] if spool else color, round(g, 2), round(g * ppg, 2), source))
            if spool and source == "live":
                self.db.execute("UPDATE filament_spools SET last_used_at = ?, first_used_at = COALESCE(first_used_at, ?) "
                                "WHERE id = ?", (now, job["started_at"] if job else now, spool["id"]))
            elif spool:
                left = max(0.0, spool["remaining_g"] - g)
                self.db.execute("UPDATE filament_spools SET remaining_g = ?, last_used_at = ?, "
                                "first_used_at = COALESCE(first_used_at, ?) WHERE id = ?",
                                (round(left, 1), now, job["started_at"] if job else now, spool["id"]))
                if left < low_g <= spool["remaining_g"] or (left <= 5 < spool["remaining_g"]):
                    p = self.db.get_printer(pid)
                    self.manager.events.emit("filament_low", pid, {
                        "spool_id": spool["id"], "label": self.label(spool), "remaining_g": round(left),
                        "slot_label": slot_label(spool["slot"], p["kind"] if p else None)})
        self._changed()

    def usage(self, job_id: int) -> list[dict]:
        return self.db.query("SELECT * FROM filament_usage WHERE job_id = ? ORDER BY id", (job_id,))

    def set_usage(self, job_id: int, items: list[dict]):
        """Replace the filament use of a print (manual correction). Spool weights are adjusted by the difference."""
        if not self.db.one("SELECT 1 FROM print_jobs WHERE id = ?", (job_id,)):
            raise LookupError(tr("Print not found"))
        for old in self.usage(job_id):
            if old["spool_id"]:
                self.db.execute("UPDATE filament_spools SET remaining_g = remaining_g + ? WHERE id = ?",
                                (old["grams"], old["spool_id"]))
        self.db.execute("DELETE FROM filament_usage WHERE job_id = ?", (job_id,))
        default_ppg = self.prefs.get("default_price_per_kg") / 1000
        for it in items:
            g = float(it.get("grams") or 0)
            if g <= 0:
                continue
            spool = self.db.one("SELECT * FROM filament_spools WHERE id = ?", (it["spool_id"],)) if it.get("spool_id") else None
            ppg = (spool["price"] / spool["net_weight_g"]) if spool and spool["price"] and spool["net_weight_g"] else default_ppg
            self.db.execute(
                "INSERT INTO filament_usage (job_id, spool_id, material, color_hex, grams, cost, source) VALUES (?,?,?,?,?,?,'manual')",
                (job_id, spool["id"] if spool else None, spool["material"] if spool else (it.get("material") or ""),
                 spool["color_hex"] if spool else "", round(g, 2), round(g * ppg, 2)))
            if spool:
                self.db.execute("UPDATE filament_spools SET remaining_g = MAX(0, remaining_g - ?) WHERE id = ?", (g, spool["id"]))
        self._changed()

    def printers_overview(self) -> list[dict]:
        """Each printer with its loaded spools and (for Bambu) what the AMS reports."""
        spools = [s for s in self.list_spools() if s["state"] == "loaded"]
        out = []
        for p in self.db.list_printers():
            rt = getattr(self.manager, "printers", {}).get(p["id"])
            ams = ((rt.state.extra or {}).get("ams") or []) if rt else []
            out.append({"id": p["id"], "name": p["name"], "kind": p["kind"], "group": p["group_name"],
                        "spools": [s for s in spools if s["printer_id"] == p["id"]],
                        "ams": [{**a, "global_slot": a["unit"] * 4 + a["slot"],
                                 "label": slot_label(a["unit"] * 4 + a["slot"], "bambu")} for a in ams]})
        return out
