"""Spoolman-compatible API, so tools made for Spoolman work with our spools as they are:
Klipper/Moonraker (and Mainsail, Fluidd, KlipperScreen), the OctoPrint Spoolman plugin, OrcaSlicer,
Home Assistant and scripts.

Spoolman has no login, so those tools can't send an API key. The key goes in the address instead:
``[spoolman] server: http://<this computer>:<port>/spoolman/<api key>``. Moonraker adds ``/api/v1/...``
to that. The same routes are also served under our own ``/api/v1`` (key in the Authorization header).

The field names, units and shapes follow Spoolman's API v1 (https://donkie.github.io/Spoolman/).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from .. import currency

from ..i18n import tr
from ..publicapi.routes import require_write

log = logging.getLogger(__name__)
SPOOLMAN_VERSION = "0.22.1"   # the Spoolman API version these routes behave like
KEY_PREFIX = "/spoolman/"


def iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def _extra_out(extra: dict | None) -> dict[str, str]:
    # Spoolman sends extra field values JSON-encoded: 42 -> "42", "hi" -> "\"hi\""
    return {k: json.dumps(v) for k, v in (extra or {}).items()}


def _extra_in(extra: dict | None) -> dict:
    out = {}
    for k, v in (extra or {}).items():
        try:
            out[k] = json.loads(v) if isinstance(v, str) else v
        except ValueError:
            out[k] = v
    return out


def _hex_out(h: str | None) -> str | None:
    return h.lstrip("#").upper() if h else None


def _hex_in(h: str | None) -> str | None:
    if not h:
        return None
    h = "#" + h.strip().lstrip("#")
    return h[:7].lower() if len(h) >= 7 else None


def vendor_out(v: dict | None) -> dict | None:
    if not v:
        return None
    return {"id": v["id"], "registered": iso(v["created_at"]), "name": v["name"], "comment": v.get("note") or None,
            "empty_spool_weight": v.get("empty_spool_g"), "external_id": v.get("external_id"), "extra": _extra_out(v.get("extra"))}


def filament_out(p: dict, vendor: dict | None) -> dict:
    hexes = [h for h in (p.get("color_hexes") or "").split(",") if h]
    out = {"id": p["id"], "registered": iso(p.get("created_at")), "name": p.get("name") or p.get("color_name") or None,
           "material": p.get("material"), "price": p.get("price") or None, "density": p.get("density") or 1.24,
           "diameter": p.get("diameter") or 1.75, "weight": p.get("net_weight_g"), "spool_weight": p.get("empty_spool_g"),
           "article_number": p.get("article_nr") or None, "comment": p.get("note") or None,
           "settings_extruder_temp": p.get("extruder_temp"), "settings_bed_temp": p.get("bed_temp"),
           "color_hex": None if len(hexes) > 1 else _hex_out(p.get("color_hex")),
           "multi_color_hexes": ",".join(_hex_out(h) for h in hexes) if len(hexes) > 1 else None,
           "multi_color_direction": (p.get("multi_color") or "coaxial") if len(hexes) > 1 else None,
           "external_id": p.get("external_id"), "extra": _extra_out(p.get("extra")), "tags": []}
    if vendor:
        out["vendor"] = vendor_out(vendor)
    return out


class Spoolman:
    """Turns our spools into Spoolman's shapes and back."""

    def __init__(self, app, svc):
        self.app, self.svc, self.cat = app, svc, svc.catalog

    def _vendors(self) -> dict[int, dict]:
        return {v["id"]: v for v in self.cat.vendors()}

    def filament(self, fid: int) -> dict:
        p = self.cat.product(fid)
        if not p:
            raise HTTPException(404, tr("Filament type not found"))
        return filament_out(p, self.cat.vendor(p["vendor_id"]) if p["vendor_id"] else None)

    def spool(self, s: dict, products: dict | None = None, vendors: dict | None = None) -> dict:
        p = (products or {}).get(s["filament_id"]) if products is not None else (
            self.cat.product(s["filament_id"]) if s.get("filament_id") else None)
        if p is None:  # not linked to a type (shouldn't happen): describe it from the spool itself
            p = {"id": 0, "material": s["material"], "color_name": s["color_name"], "color_hex": s["color_hex"],
                 "color_hexes": ",".join(s.get("color_hexes") or []), "density": s["density"], "diameter": s["diameter"],
                 "net_weight_g": s["net_weight_g"], "empty_spool_g": s["empty_spool_g"], "created_at": s["created_at"]}
        vendor = None
        if p.get("vendor_id"):
            vendor = (vendors or {}).get(p["vendor_id"]) if vendors is not None else self.cat.vendor(p["vendor_id"])
        where = s["location"]
        if s.get("printer_name"):
            where = f"{s['printer_name']} {s['slot_label']}".strip()
        return {
            "id": s["id"], "registered": iso(s["created_at"]), "first_used": iso(s.get("first_used_at")),
            "last_used": iso(s.get("last_used_at")), "filament": filament_out(p, vendor), "price": s["price"] or None,
            "remaining_weight": round(s["remaining_g"], 2), "initial_weight": s["net_weight_g"],
            "spool_weight": s["empty_spool_g"], "used_weight": s["used_g"],
            "remaining_length": round(s["remaining_m"] * 1000, 1), "used_length": round(s["used_m"] * 1000, 1),
            "location": where or None, "lot_nr": s.get("lot_nr") or None, "comment": s.get("note") or None,
            "archived": s["state"] == "empty", "extra": _extra_out(s.get("extra")), "tags": [],
        }

    def spools(self, allow_archived: bool) -> list[dict]:
        products = {p["id"]: p for p in self.cat.products()}
        vendors = self._vendors()
        return [self.spool(s, products, vendors) for s in self.svc.list_spools(include_empty=allow_archived)]

    def get_spool(self, sid: int) -> dict:
        s = self.svc.get(sid)
        if not s:
            raise HTTPException(404, tr("Spool not found"))
        return self.spool(s)


# ---------------------------------------------------------------- request bodies
class VendorIn(BaseModel):
    name: str | None = Field(None, max_length=60)
    comment: str | None = Field(None, max_length=500)
    empty_spool_weight: float | None = Field(None, ge=0, le=5000)
    external_id: str | None = Field(None, max_length=200)
    extra: dict[str, str] | None = None


class FilamentIn(BaseModel):
    name: str | None = Field(None, max_length=80)
    vendor_id: int | None = None
    material: str | None = Field(None, max_length=30)
    price: float | None = Field(None, ge=0)
    density: float | None = Field(None, gt=0, le=20)
    diameter: float | None = Field(None, gt=0, lt=5)
    weight: float | None = Field(None, gt=0, le=50000)
    spool_weight: float | None = Field(None, ge=0, le=5000)
    article_number: str | None = Field(None, max_length=60)
    comment: str | None = Field(None, max_length=500)
    settings_extruder_temp: int | None = Field(None, ge=0, le=500)
    settings_bed_temp: int | None = Field(None, ge=0, le=200)
    color_hex: str | None = Field(None, max_length=9)
    multi_color_hexes: str | None = Field(None, max_length=200)
    multi_color_direction: str | None = None
    external_id: str | None = Field(None, max_length=200)
    extra: dict[str, str] | None = None


class SpoolIn(BaseModel):
    filament_id: int | None = None
    price: float | None = Field(None, ge=0)
    initial_weight: float | None = Field(None, gt=0, le=50000)
    spool_weight: float | None = Field(None, ge=0, le=5000)
    remaining_weight: float | None = Field(None, ge=0, le=50000)
    used_weight: float | None = Field(None, ge=0, le=50000)
    location: str | None = Field(None, max_length=130)
    lot_nr: str | None = Field(None, max_length=60)
    comment: str | None = Field(None, max_length=500)
    archived: bool | None = None
    extra: dict[str, str] | None = None
    first_used: str | None = None
    last_used: str | None = None


class UseIn(BaseModel):
    use_weight: float | None = Field(None, ge=-50000, le=50000)
    use_length: float | None = Field(None, ge=-10_000_000, le=10_000_000)


class MeasureIn(BaseModel):
    weight: float = Field(ge=0, le=50000)


def _filament_fields(b: FilamentIn, partial: bool) -> dict:
    d = b.model_dump(exclude_unset=partial)
    out = {}
    m = {"name": "name", "vendor_id": "vendor_id", "material": "material", "price": "price", "density": "density",
         "diameter": "diameter", "weight": "net_weight_g", "spool_weight": "empty_spool_g", "article_number": "article_nr",
         "comment": "note", "settings_extruder_temp": "extruder_temp", "settings_bed_temp": "bed_temp",
         "external_id": "external_id"}
    for k, ours in m.items():
        if k not in d:
            continue
        if d[k] is not None:
            out[ours] = d[k]
        elif ours in ("name", "article_nr", "note"):
            out[ours] = ""
        elif ours not in ("net_weight_g", "diameter", "price", "material"):  # NOT NULL columns keep their value
            out[ours] = None
    if "color_hex" in d:
        out["color_hex"] = _hex_in(d["color_hex"]) or "#888888"
    if "multi_color_hexes" in d:
        hexes = [_hex_in(h) for h in (d["multi_color_hexes"] or "").split(",")]
        out["color_hexes"] = [h for h in hexes if h]
        if len(out["color_hexes"]) > 1 and "color_hex" not in out:
            out["color_hex"] = out["color_hexes"][0]
    if "multi_color_direction" in d:
        out["multi_color"] = d["multi_color_direction"] or ""
    if "extra" in d and d["extra"] is not None:
        out["extra"] = _extra_in(d["extra"])
    return out


def _parse_time(v: str | None) -> float | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def printer_for_ip(db, ip: str) -> dict | None:
    """The printer that has this address (Moonraker/OctoPrint report usage from the printer's own computer)."""
    if not ip:
        return None
    for p in db.list_printers():
        host = str((p.get("config") or {}).get("host") or "")
        if not host:
            continue
        h = urlsplit(host if "//" in host else "http://" + host).hostname
        if h == ip:
            return p
    return None


def create_router(app, svc, prefix: str, with_ws: bool) -> APIRouter:
    sm = Spoolman(app, svc)
    cat = svc.catalog
    r = APIRouter(prefix=prefix, tags=["Spoolman-compatible"])
    write = [Depends(require_write)]

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def page(items: list, response: Response, limit: int | None, offset: int) -> list:
        response.headers["X-Total-Count"] = str(len(items))
        items = items[offset:]
        return items[:limit] if limit else items

    # ---- info ----------------------------------------------------------
    @r.get("/info", summary="Spoolman info")
    def info():
        return {"version": SPOOLMAN_VERSION, "debug_mode": False, "automatic_backups": True, "data_dir": "",
                "logs_dir": "", "backups_dir": "", "db_type": "sqlite", "git_commit": None, "build_date": None}

    @r.get("/health")
    def health():
        return {"status": "healthy"}

    # ---- vendors ---------------------------------------------------------
    @r.get("/vendor")
    def vendors(response: Response, name: str | None = None, limit: int | None = None, offset: int = 0):
        items = [vendor_out(v) for v in cat.vendors() if not name or name.lower() in v["name"].lower()]
        return page(items, response, limit, offset)

    @r.get("/vendor/{vid}")
    def vendor(vid: int):
        v = cat.vendor(vid)
        if not v:
            raise HTTPException(404, tr("Maker not found"))
        return vendor_out(v)

    def _vendor_fields(b: VendorIn) -> dict:
        d = b.model_dump(exclude_unset=True)
        out = {k2: d[k1] for k1, k2 in (("name", "name"), ("comment", "note"), ("empty_spool_weight", "empty_spool_g"),
                                         ("external_id", "external_id")) if k1 in d}
        if "note" in out and out["note"] is None:
            out["note"] = ""
        if d.get("extra") is not None:
            out["extra"] = _extra_in(d["extra"])
        return out

    @r.post("/vendor", dependencies=write)
    def add_vendor(b: VendorIn):
        return vendor_out(cat.vendor(guard(cat.save_vendor, None, _vendor_fields(b))))

    @r.patch("/vendor/{vid}", dependencies=write)
    def patch_vendor(vid: int, b: VendorIn):
        guard(cat.save_vendor, vid, _vendor_fields(b))
        return vendor_out(cat.vendor(vid))

    @r.delete("/vendor/{vid}", dependencies=write)
    def del_vendor(vid: int):
        if not cat.vendor(vid):
            raise HTTPException(404, tr("Maker not found"))
        cat.delete_vendor(vid)
        return {"message": "Success!"}

    # ---- filaments -----------------------------------------------------------
    @r.get("/filament")
    def filaments(response: Response, vendor_id: int | None = Query(None, alias="vendor.id"),
                  material: str | None = None, limit: int | None = None, offset: int = 0):
        vendors_ = sm._vendors()
        items = [filament_out(p, vendors_.get(p["vendor_id"])) for p in cat.products()
                 if (vendor_id is None or p["vendor_id"] == vendor_id)
                 and (not material or material.lower() == (p["material"] or "").lower())]
        return page(items, response, limit, offset)

    @r.get("/filament/{fid}")
    def filament(fid: int):
        return sm.filament(fid)

    @r.post("/filament", dependencies=write)
    def add_filament(b: FilamentIn):
        f = _filament_fields(b, partial=False)
        f.setdefault("color_name", f.get("name") or "")
        return sm.filament(guard(cat.save_product, None, f))

    @r.patch("/filament/{fid}", dependencies=write)
    def patch_filament(fid: int, b: FilamentIn):
        guard(cat.save_product, fid, _filament_fields(b, partial=True))
        return sm.filament(fid)

    @r.delete("/filament/{fid}", dependencies=write)
    def del_filament(fid: int):
        if not cat.product(fid):
            raise HTTPException(404, tr("Filament type not found"))
        cat.delete_product(fid)
        return {"message": "Success!"}

    # ---- spools ---------------------------------------------------------------
    @r.get("/spool")
    def spools(response: Response, allow_archived: bool = False, filament_id: int | None = Query(None, alias="filament.id"),
               location: str | None = None, limit: int | None = None, offset: int = 0):
        items = [s for s in sm.spools(allow_archived)
                 if (filament_id is None or s["filament"]["id"] == filament_id)
                 and (location is None or (s["location"] or "").lower() == location.lower())]
        return page(items, response, limit, offset)

    @r.get("/spool/{sid}")
    def spool(sid: int):
        return sm.get_spool(sid)

    def _spool_fields(b: SpoolIn, row: dict | None) -> dict:
        d = b.model_dump(exclude_unset=True)
        out: dict = {}
        if d.get("filament_id") is not None:
            out["filament_id"] = d["filament_id"]
        for k1, k2 in (("price", "price"), ("initial_weight", "net_weight_g"), ("spool_weight", "empty_spool_g"),
                       ("location", "location"), ("lot_nr", "lot_nr"), ("comment", "note")):
            if k1 in d:
                out[k2] = d[k1] if d[k1] is not None else ("" if k2 in ("location", "lot_nr", "note") else None)
        net = out.get("net_weight_g") or (row["net_weight_g"] if row else None)
        if d.get("remaining_weight") is not None:
            out["remaining_g"] = d["remaining_weight"]
        elif d.get("used_weight") is not None and net:
            out["remaining_g"] = max(0.0, net - d["used_weight"])
        if d.get("extra") is not None:
            out["extra"] = _extra_in(d["extra"])
        return out

    @r.post("/spool", dependencies=write)
    def add_spool(b: SpoolIn):
        if not b.filament_id or not cat.product(b.filament_id):
            raise HTTPException(400, tr("Filament type not found"))
        f = _spool_fields(b, None)
        f["state"] = "empty" if b.archived else "opened" if (b.used_weight or 0) > 0 else "sealed"
        sid = guard(svc.add, f, 1)[0]
        times = {k: _parse_time(getattr(b, k2)) for k, k2 in (("first_used_at", "first_used"), ("last_used_at", "last_used"))}
        times = {k: v for k, v in times.items() if v}
        if times:
            svc.db.execute(f"UPDATE filament_spools SET {', '.join(k + ' = ?' for k in times)} WHERE id = ?", (*times.values(), sid))
        return sm.get_spool(sid)

    @r.patch("/spool/{sid}", dependencies=write)
    def patch_spool(sid: int, b: SpoolIn):
        row = svc.get(sid)
        if not row:
            raise HTTPException(404, tr("Spool not found"))
        f = _spool_fields(b, row)
        if f:
            guard(svc.update, sid, f)
        if b.archived is True and row["state"] != "empty":
            guard(svc.set_state, sid, "empty")
        elif b.archived is False and row["state"] == "empty":
            svc.restore(sid)
        return sm.get_spool(sid)

    @r.delete("/spool/{sid}", dependencies=write)
    def del_spool(sid: int):
        if not svc.get(sid):
            raise HTTPException(404, tr("Spool not found"))
        svc.delete(sid)
        return {"message": "Success!"}

    @r.put("/spool/{sid}/use", dependencies=write)
    async def use(sid: int, b: UseIn, request: Request):
        if (b.use_weight is None) == (b.use_length is None):
            raise HTTPException(400, tr("Send use_weight or use_length"))
        row = svc.get(sid)
        if not row:
            raise HTTPException(404, tr("Spool not found"))
        if row["state"] != "loaded":
            # Klipper/OctoPrint report from the printer's own computer: that tells us which printer the spool is in
            p = printer_for_ip(svc.db, (request.client.host if request.client else "") or "")
            if p and p["kind"] in ("moonraker", "octoprint"):
                with contextlib.suppress(LookupError, ValueError):
                    svc.load(sid, p["id"], 0)
        svc.use(sid, grams=b.use_weight, length_mm=b.use_length)
        return sm.get_spool(sid)

    @r.put("/spool/{sid}/measure", dependencies=write)
    def measure(sid: int, b: MeasureIn):
        guard(svc.weigh, sid, b.weight)
        return sm.get_spool(sid)

    # ---- lists the Spoolman web client and front-ends ask for ---------------------
    @r.get("/location")
    def locations():
        return [loc["name"] for loc in cat.locations()]

    @r.get("/material")
    def materials_():
        return sorted({p["material"] for p in cat.products() if p["material"]}, key=str.lower)

    @r.get("/lot-number")
    def lot_numbers():
        return sorted({s["lot_nr"] for s in svc.list_spools(True) if s.get("lot_nr")})

    @r.get("/article-number")
    def article_numbers():
        return sorted({p["article_nr"] for p in cat.products() if p.get("article_nr")})

    @r.get("/field/{entity}")
    def fields(entity: str):
        kinds = {"text": "text", "number": "float", "yesno": "boolean", "choice": "choice", "date": "datetime"}
        return [{"key": f["key"], "name": f["name"], "field_type": kinds[f["kind"]], "unit": f["unit"] or None,
                 "choices": f["choices"] or None, "multi_choice": False if f["kind"] == "choice" else None,
                 "order": i, "default_value": None, "entity_type": entity}
                for i, f in enumerate(cat.fields()) if f["entity"] == entity]

    @r.get("/setting/{name}")
    def setting(name: str):
        if name == "currency":
            return {"value": json.dumps(currency.code(svc.db)), "is_set": True, "type": "string"}
        raise HTTPException(404, "Setting not found")

    # ---- live changes (Moonraker keeps this open and reads "deleted" events) ----------
    if with_ws:
        async def socket(ws: WebSocket, resource: str, rid: int | None):
            await ws.accept()
            q: asyncio.Queue = asyncio.Queue(maxsize=200)
            loop = asyncio.get_running_loop()

            def on_change(event: str, sid: int):
                if resource not in ("", "spool") or (rid is not None and sid != rid):
                    return
                payload = None
                if event != "deleted":
                    s = svc.get(sid)
                    payload = sm.spool(s) if s else None
                if payload is None:
                    payload = {"id": sid}
                msg = {"type": event, "resource": "spool", "date": iso(time.time()), "payload": payload}
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(lambda: q.full() or q.put_nowait(msg))

            svc.listeners.append(on_change)
            try:
                reader = asyncio.create_task(ws.receive_text())
                while True:
                    getter = asyncio.create_task(q.get())
                    done, _ = await asyncio.wait({reader, getter}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
                    if reader in done:  # the client closed (or sent something we don't need)
                        getter.cancel()
                        reader.result()
                        reader = asyncio.create_task(ws.receive_text())
                        continue
                    if getter in done:
                        await ws.send_text(json.dumps(getter.result()))
                    else:
                        getter.cancel()
            except (WebSocketDisconnect, RuntimeError):
                pass
            finally:
                with contextlib.suppress(ValueError):
                    svc.listeners.remove(on_change)
                with contextlib.suppress(Exception):
                    reader.cancel()

        @r.websocket("")
        async def ws_all(ws: WebSocket):
            await socket(ws, "", None)

        @r.websocket("/spool")
        async def ws_spools(ws: WebSocket):
            await socket(ws, "spool", None)

        @r.websocket("/spool/{sid}")
        async def ws_spool(ws: WebSocket, sid: int):
            await socket(ws, "spool", sid)

        @r.websocket("/filament")
        async def ws_filaments(ws: WebSocket):
            await socket(ws, "filament", None)

        @r.websocket("/vendor")
        async def ws_vendors(ws: WebSocket):
            await socket(ws, "vendor", None)

    return r
