"""Move spools in and out: export to CSV/JSON, and bring everything over from a Spoolman server."""
from __future__ import annotations

import csv
import io
import json
import time
from datetime import datetime

import httpx

from ..i18n import tr
from .catalog import clean_place

EXPORT_COLUMNS = ["id", "brand", "material", "color_name", "color_hex", "state", "remaining_g", "net_weight_g",
                  "empty_spool_g", "remaining_m", "price", "location", "printer", "lot_nr", "note", "created",
                  "first_used", "last_used"]


def _day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def export_rows(svc) -> list[dict]:
    fields = [f for f in svc.catalog.fields() if f["entity"] == "spool"]
    out = []
    for s in svc.list_spools(include_empty=True):
        row = {k: s.get(k) for k in EXPORT_COLUMNS if k in s}
        row.update(printer=f"{s['printer_name']} {s['slot_label']}".strip() if s.get("printer_name") else "",
                   created=_day(s["created_at"]), first_used=_day(s.get("first_used_at")), last_used=_day(s.get("last_used_at")))
        for f in fields:
            row[f["name"]] = s["extra"].get(f["key"], "")
        out.append(row)
    return out


def export_csv(svc) -> str:
    rows = export_rows(svc)
    cols = EXPORT_COLUMNS + [f["name"] for f in svc.catalog.fields() if f["entity"] == "spool"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])
    return buf.getvalue()


def _ts(v) -> float | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _hex(h) -> str:
    h = str(h or "").strip().lstrip("#")
    return ("#" + h[:6]).lower() if len(h) >= 6 else "#888888"


async def fetch_spoolman(url: str) -> dict:
    base = url.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    if base.endswith("/api/v1"):
        base = base[:-7]
    try:
        async with httpx.AsyncClient(timeout=20, trust_env=False) as c:
            out = {}
            for k, path in (("vendors", "/api/v1/vendor"), ("filaments", "/api/v1/filament"),
                            ("spools", "/api/v1/spool?allow_archived=true")):
                r = await c.get(base + path)
                r.raise_for_status()
                out[k] = r.json()
                if not isinstance(out[k], list):
                    raise ValueError
            return out
    except (httpx.HTTPError, ValueError) as e:
        raise ValueError(tr("Could not read Spoolman at {url}. Check the address, e.g. http://192.168.1.20:7912", url=base)) from e


def import_spoolman(svc, data: dict) -> dict:
    """Vendors, filament types and spools from Spoolman. Spools already brought over are skipped."""
    cat = svc.catalog
    done = set(svc.prefs.get("imported_spoolman") or [])
    vmap, fmap = {}, {}
    for v in data.get("vendors") or []:
        vid = cat.vendor_id(v.get("name"))
        if vid:
            vmap[v["id"]] = vid
            cur = cat.vendor(vid)
            if cur and cur["empty_spool_g"] is None and v.get("empty_spool_weight") is not None:
                cat.save_vendor(vid, {"empty_spool_g": v["empty_spool_weight"]})
    for f in data.get("filaments") or []:
        hexes = [_hex(h) for h in (f.get("multi_color_hexes") or "").split(",") if h]
        vendor_id = vmap.get((f.get("vendor") or {}).get("id"))
        if vendor_id is None and f.get("vendor"):
            vendor_id = cat.vendor_id(f["vendor"].get("name"))
        name = (f.get("name") or "").strip()
        fields = {"vendor_id": vendor_id, "name": "", "material": (f.get("material") or "").strip() or "PLA",
                  "color_name": name, "color_hex": hexes[0] if hexes else _hex(f.get("color_hex")),
                  "color_hexes": hexes, "multi_color": f.get("multi_color_direction") or "",
                  "density": f.get("density"), "diameter": f.get("diameter") or 1.75,
                  "net_weight_g": f.get("weight") or 1000, "empty_spool_g": f.get("spool_weight"),
                  "price": f.get("price") or 0, "extruder_temp": f.get("settings_extruder_temp"),
                  "bed_temp": f.get("settings_bed_temp"), "article_nr": f.get("article_number") or "",
                  "note": f.get("comment") or "", "external_id": f.get("external_id")}
        brand = cat.vendor(vendor_id)["name"] if vendor_id else ""
        fid = cat.find_product(brand, fields["material"], name, fields["diameter"])
        fmap[f["id"]] = cat.save_product(fid, fields)
    added = 0
    locations = set()
    for s in data.get("spools") or []:
        if s.get("id") in done:
            continue
        f = s.get("filament") or {}
        fid = fmap.get(f.get("id"))
        if not fid:
            continue
        initial = s.get("initial_weight") or f.get("weight") or 1000
        remaining = s.get("remaining_weight")
        if remaining is None:
            remaining = max(0.0, initial - (s.get("used_weight") or 0))
        used = (s.get("used_weight") or 0) > 0
        state = "empty" if s.get("archived") else ("opened" if used else "sealed")
        loc = clean_place(s.get("location"))
        if loc:
            locations.add(loc)
        body = {"filament_id": fid, "net_weight_g": initial, "remaining_g": remaining, "location": loc,
                "lot_nr": (s.get("lot_nr") or "")[:60], "note": (s.get("comment") or "")[:500], "state": "opened" if used else "sealed"}
        if s.get("price") is not None:
            body["price"] = s["price"]
        if s.get("spool_weight") is not None:
            body["empty_spool_g"] = s["spool_weight"]
        sid = svc.add(body, 1)[0]
        upd = {"first_used_at": _ts(s.get("first_used")), "last_used_at": _ts(s.get("last_used")),
               "created_at": _ts(s.get("registered"))}
        upd = {k: v for k, v in upd.items() if v}
        if state == "empty":
            upd.update(state="empty", emptied_at=time.time())
        if upd:
            svc.db.execute(f"UPDATE filament_spools SET {', '.join(k + ' = ?' for k in upd)} WHERE id = ?", (*upd.values(), sid))
        done.add(s["id"])
        added += 1
    for loc in sorted(locations):
        cat.add_location(loc)
    svc.prefs.update({"imported_spoolman": sorted(done)})
    svc._changed()
    return {"vendors": len(vmap), "filaments": len(fmap), "spools": added}


def json_dump(svc) -> str:
    return json.dumps({"spools": export_rows(svc), "filaments": svc.catalog.products(),
                       "makers": svc.catalog.vendors(), "places": svc.catalog.locations()}, ensure_ascii=False, indent=1)
