"""Filament catalog: makers (vendors), filament types (products), places and the owner's own fields.

A spool keeps its own copy of brand/material/colour (so everything that reads spools keeps working),
and points to the filament type it is (`filament_id`). Adding a spool by hand finds or creates the
type by itself, so the catalog fills up without any extra work. Editing a type updates its spools.
"""
from __future__ import annotations

import json
import re
import time

from ..db import Database
from ..i18n import tr

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
VENDOR_FIELDS = ("name", "empty_spool_g", "note", "external_id")
PRODUCT_FIELDS = ("vendor_id", "name", "material", "color_name", "color_hex", "color_hexes", "multi_color", "density",
                  "diameter", "net_weight_g", "empty_spool_g", "price", "extruder_temp", "bed_temp", "article_nr",
                  "note", "external_id")
# what a spool copies from its filament type when the type is edited
SYNCED = ("material", "color_name", "color_hex", "color_hexes", "diameter")
FIELD_KINDS = ("text", "number", "yesno", "choice", "date")
MULTI = ("", "coaxial", "longitudinal")


def clean_hexes(value) -> str:
    """'#aa0000,#00aa00' from a list or a comma text; bad entries are dropped. Fewer than 2 = not multi-colour."""
    items = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    out = []
    for h in items:
        h = str(h).strip()
        if h and not h.startswith("#"):
            h = "#" + h
        if HEX.match(h[:7]):
            out.append(h[:7].lower())
    return ",".join(out) if len(out) >= 2 else ""


def _extra_in(value) -> str:
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            value = {}
    return json.dumps({str(k)[:40]: v for k, v in (value or {}).items() if v not in (None, "")})


def _extra_out(row: dict) -> dict:
    try:
        row["extra"] = json.loads(row.get("extra") or "{}")
    except ValueError:
        row["extra"] = {}
    return row


class Catalog:
    def __init__(self, db: Database, prefs, changed):
        self.db = db
        self.prefs = prefs
        self.changed = changed

    # ---- makers --------------------------------------------------------
    def vendors(self) -> list[dict]:
        rows = self.db.query(
            "SELECT v.*, (SELECT COUNT(*) FROM filament_products p WHERE p.vendor_id = v.id) AS filaments, "
            "(SELECT COUNT(*) FROM filament_spools s JOIN filament_products p ON p.id = s.filament_id "
            " WHERE p.vendor_id = v.id AND s.state != 'empty') AS spools "
            "FROM filament_vendors v ORDER BY v.name COLLATE NOCASE")
        return [_extra_out(r) for r in rows]

    def vendor(self, vid: int) -> dict | None:
        r = self.db.one("SELECT * FROM filament_vendors WHERE id = ?", (vid,))
        return _extra_out(r) if r else None

    def vendor_id(self, name: str | None, create: bool = True) -> int | None:
        name = (name or "").strip()[:60]
        if not name:
            return None
        r = self.db.one("SELECT id FROM filament_vendors WHERE name = ? COLLATE NOCASE", (name,))
        if r:
            return r["id"]
        if not create:
            return None
        return self.db.execute("INSERT INTO filament_vendors (name, created_at) VALUES (?, ?)", (name, time.time()))

    def save_vendor(self, vid: int | None, data: dict) -> int:
        f = {k: data[k] for k in VENDOR_FIELDS if k in data}
        if "extra" in data:
            f["extra"] = _extra_in(data["extra"])
        if "name" in f:
            f["name"] = (f["name"] or "").strip()[:60]
            if not f["name"]:
                raise ValueError(tr("Give the maker a name"))
            other = self.db.one("SELECT id FROM filament_vendors WHERE name = ? COLLATE NOCASE", (f["name"],))
            if other and other["id"] != vid:
                raise ValueError(tr("{name} is already there", name=f["name"]))
        if vid is None:
            if "name" not in f:
                raise ValueError(tr("Give the maker a name"))
            vid = self.db.execute(f"INSERT INTO filament_vendors ({', '.join(f)}, created_at) VALUES "
                                  f"({', '.join('?' * len(f))}, ?)", (*f.values(), time.time()))
        else:
            if not self.vendor(vid):
                raise LookupError(tr("Maker not found"))
            if f:
                self.db.execute(f"UPDATE filament_vendors SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), vid))
            if "name" in f:  # the spools show the maker's name as their brand
                self.db.execute("UPDATE filament_spools SET brand = ? WHERE filament_id IN "
                                "(SELECT id FROM filament_products WHERE vendor_id = ?)", (f["name"], vid))
        self.changed()
        return vid

    def delete_vendor(self, vid: int):
        self.db.execute("DELETE FROM filament_vendors WHERE id = ?", (vid,))
        self.changed()

    # ---- filament types ------------------------------------------------
    def products(self) -> list[dict]:
        rows = self.db.query(
            "SELECT p.*, v.name AS vendor, "
            "(SELECT COUNT(*) FROM filament_spools s WHERE s.filament_id = p.id AND s.state != 'empty') AS spools, "
            "(SELECT COALESCE(SUM(remaining_g), 0) FROM filament_spools s WHERE s.filament_id = p.id AND s.state != 'empty') AS grams, "
            "(SELECT COUNT(*) FROM filament_spools s WHERE s.filament_id = p.id) AS spools_ever "
            "FROM filament_products p LEFT JOIN filament_vendors v ON v.id = p.vendor_id "
            "ORDER BY v.name COLLATE NOCASE, p.material COLLATE NOCASE, p.color_name COLLATE NOCASE")
        return [self._product_out(r) for r in rows]

    def product(self, fid: int) -> dict | None:
        r = self.db.one("SELECT p.*, v.name AS vendor FROM filament_products p "
                        "LEFT JOIN filament_vendors v ON v.id = p.vendor_id WHERE p.id = ?", (fid,))
        return self._product_out(r) if r else None

    @staticmethod
    def _product_out(r: dict) -> dict:
        r = _extra_out(dict(r))
        r["vendor"] = r.get("vendor") or ""
        r["label"] = " ".join(x for x in (r["vendor"], r["material"], r["color_name"] or r["name"]) if x)
        return r

    def _product_fields(self, data: dict) -> dict:
        f = {k: data[k] for k in PRODUCT_FIELDS if k in data}
        if "vendor" in data and "vendor_id" not in data:
            f["vendor_id"] = self.vendor_id(data["vendor"])
        if "color_hexes" in f:
            f["color_hexes"] = clean_hexes(f["color_hexes"])
        if "multi_color" in f and f["multi_color"] not in MULTI:
            f["multi_color"] = ""
        if "color_hex" in f and not HEX.match(f["color_hex"] or ""):
            f["color_hex"] = "#888888"
        for k in ("name", "material", "color_name", "article_nr", "note"):
            if k in f:
                f[k] = (f[k] or "").strip()
        if "extra" in data:
            f["extra"] = _extra_in(data["extra"])
        return f

    def save_product(self, fid: int | None, data: dict) -> int:
        f = self._product_fields(data)
        if fid is None:
            if not f.get("material"):
                raise ValueError(tr("Choose a material"))
            fid = self.db.execute(f"INSERT INTO filament_products ({', '.join(f)}, created_at) VALUES "
                                  f"({', '.join('?' * len(f))}, ?)", (*f.values(), time.time()))
        else:
            if not self.product(fid):
                raise LookupError(tr("Filament type not found"))
            if "material" in f and not f["material"]:
                raise ValueError(tr("Choose a material"))
            if f:
                self.db.execute(f"UPDATE filament_products SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), fid))
            self.sync_spools(fid)
        self.changed()
        return fid

    def sync_spools(self, fid: int):
        p = self.product(fid)
        if not p:
            return
        vals = {k: p[k] for k in SYNCED}
        vals["brand"] = p["vendor"]
        self.db.execute(f"UPDATE filament_spools SET {', '.join(k + ' = ?' for k in vals)} WHERE filament_id = ?",
                        (*vals.values(), fid))

    def delete_product(self, fid: int):
        # the spools keep their brand/material/colour, they just aren't linked any more
        self.db.execute("DELETE FROM filament_products WHERE id = ?", (fid,))
        self.changed()

    def find_product(self, brand: str | None, material: str, color_name: str, diameter: float = 1.75) -> int | None:
        vid = self.vendor_id(brand, create=False)
        if brand and vid is None:
            return None
        r = self.db.one(
            "SELECT id FROM filament_products WHERE vendor_id IS ? AND material = ? COLLATE NOCASE "
            "AND color_name = ? COLLATE NOCASE AND abs(diameter - ?) < 0.01 ORDER BY id LIMIT 1",
            (vid, (material or "").strip(), (color_name or "").strip(), diameter or 1.75))
        return r["id"] if r else None

    def product_for_spool(self, data: dict) -> int | None:
        """The filament type for a spool typed in by hand: the existing one, or a new one made from the spool."""
        if not (data.get("material") or "").strip():
            return None
        fid = self.find_product(data.get("brand"), data["material"], data.get("color_name") or "", data.get("diameter") or 1.75)
        if fid:
            return fid
        return self.db.execute(
            "INSERT INTO filament_products (vendor_id, material, color_name, color_hex, color_hexes, diameter, net_weight_g, "
            "empty_spool_g, price, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self.vendor_id(data.get("brand")), data["material"].strip(), (data.get("color_name") or "").strip(),
             data.get("color_hex") or "#888888", clean_hexes(data.get("color_hexes")), data.get("diameter") or 1.75,
             data.get("net_weight_g") or 1000, data.get("empty_spool_g"), data.get("price") or 0, time.time()))

    def spool_defaults(self, fid: int) -> dict:
        """What a new spool of this type gets, unless the form says otherwise."""
        p = self.product(fid)
        if not p:
            raise LookupError(tr("Filament type not found"))
        out = {k: p[k] for k in SYNCED}
        out["brand"] = p["vendor"]
        out["net_weight_g"] = p["net_weight_g"]
        empty = p["empty_spool_g"]
        if empty is None and p["vendor_id"]:
            v = self.vendor(p["vendor_id"])
            empty = v and v["empty_spool_g"]
        if empty is not None:
            out["empty_spool_g"] = empty
        if p["price"]:
            out["price"] = p["price"]
        return out

    def backfill(self):
        """Link spools from before the catalog to a filament type (runs at start, cheap when done)."""
        rows = self.db.query("SELECT * FROM filament_spools WHERE filament_id IS NULL")
        for s in rows:
            fid = self.product_for_spool(s)
            if fid:
                self.db.execute("UPDATE filament_spools SET filament_id = ? WHERE id = ?", (fid, s["id"]))

    # ---- places ----------------------------------------------------------
    def locations(self) -> list[dict]:
        named = self.db.query("SELECT * FROM filament_locations ORDER BY position, name COLLATE NOCASE")
        counts = {r["location"].lower(): r for r in self.db.query(
            "SELECT location, COUNT(*) AS spools, COALESCE(SUM(remaining_g), 0) AS grams FROM filament_spools "
            "WHERE state NOT IN ('empty', 'loaded') AND location != '' GROUP BY location COLLATE NOCASE")}
        out, seen = [], set()
        for r in named:
            c = counts.get(r["name"].lower())
            out.append({"id": r["id"], "name": r["name"], "spools": c["spools"] if c else 0, "grams": round(c["grams"]) if c else 0})
            seen.add(r["name"].lower())
        for key, c in sorted(counts.items()):
            if key not in seen:  # typed on a spool but never added to the list
                out.append({"id": None, "name": c["location"], "spools": c["spools"], "grams": round(c["grams"])})
        return out

    def add_location(self, name: str) -> dict:
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError(tr("Give the place a name"))
        if not self.db.one("SELECT 1 FROM filament_locations WHERE name = ? COLLATE NOCASE", (name,)):
            pos = (self.db.one("SELECT MAX(position) AS m FROM filament_locations") or {}).get("m") or 0
            self.db.execute("INSERT INTO filament_locations (name, position) VALUES (?, ?)", (name, pos + 1))
        self.changed()
        return {"name": name}

    def rename_location(self, old: str, new: str):
        new = (new or "").strip()[:60]
        if not new:
            raise ValueError(tr("Give the place a name"))
        clash = self.db.one("SELECT id FROM filament_locations WHERE name = ? COLLATE NOCASE", (new,))
        if clash and new.lower() != old.lower():
            raise ValueError(tr("{name} is already there", name=new))
        if self.db.one("SELECT 1 FROM filament_locations WHERE name = ? COLLATE NOCASE", (old,)):
            self.db.execute("UPDATE filament_locations SET name = ? WHERE name = ? COLLATE NOCASE", (new, old))
        else:
            self.add_location(new)
        self.db.execute("UPDATE filament_spools SET location = ? WHERE location = ? COLLATE NOCASE", (new, old))
        self.changed()

    def delete_location(self, name: str):
        """The place goes; its spools stay, without a place."""
        self.db.execute("DELETE FROM filament_locations WHERE name = ? COLLATE NOCASE", (name,))
        self.db.execute("UPDATE filament_spools SET location = '' WHERE location = ? COLLATE NOCASE", (name,))
        self.changed()

    def order_locations(self, names: list[str]):
        for i, n in enumerate(names):
            if not self.db.one("SELECT 1 FROM filament_locations WHERE name = ? COLLATE NOCASE", (n,)):
                self.db.execute("INSERT INTO filament_locations (name, position) VALUES (?, ?)", (n.strip()[:60], i))
            else:
                self.db.execute("UPDATE filament_locations SET position = ? WHERE name = ? COLLATE NOCASE", (i, n))
        self.changed()

    # ---- own fields ------------------------------------------------------
    def fields(self) -> list[dict]:
        return list(self.prefs.get("fields") or [])

    def save_fields(self, fields: list[dict]) -> list[dict]:
        out, keys = [], set()
        for f in fields[:30]:
            name = (f.get("name") or "").strip()[:40]
            if not name:
                continue
            kind = f.get("kind") if f.get("kind") in FIELD_KINDS else "text"
            key = (f.get("key") or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "field")[:40]
            while key in keys:
                key += "_"
            keys.add(key)
            entity = f.get("entity") if f.get("entity") in ("spool", "filament") else "spool"
            choices = [str(c).strip()[:40] for c in (f.get("choices") or []) if str(c).strip()][:30]
            out.append({"key": key, "name": name, "kind": kind, "entity": entity, "unit": (f.get("unit") or "").strip()[:12],
                        "choices": choices if kind == "choice" else []})
        self.prefs.update({"fields": out})
        self.changed()
        return out

    def clean_extra(self, entity: str, extra: dict | None) -> dict:
        """Only known fields, with values of the right kind."""
        out = {}
        for f in self.fields():
            if f["entity"] != entity or f["key"] not in (extra or {}):
                continue
            v = extra[f["key"]]
            if v in (None, ""):
                continue
            if f["kind"] == "number":
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    raise ValueError(tr("{name} must be a number", name=f["name"]))
            elif f["kind"] == "yesno":
                v = bool(v)
            else:
                v = str(v)[:200]
                if f["kind"] == "choice" and f["choices"] and v not in f["choices"]:
                    raise ValueError(tr("{name}: choose one of the options", name=f["name"]))
            out[f["key"]] = v
        return out
