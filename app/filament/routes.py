"""REST API for filament stock: /api/filament/..."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import klipper, materials, transfer
from ..queue.search import Matcher, normalize, words
from .brands import KNOWN
from .externaldb import FilamentDB, search_key
from .service import STATES, FilamentService
from ..i18n import tr

log = logging.getLogger(__name__)
TICK_S = 30


class SpoolIn(BaseModel):
    filament_id: int | None = None   # a known filament type: it fills in what is left out
    brand: str = Field("", max_length=60)
    material: str = Field("", max_length=30)
    color_name: str = Field("", max_length=40)
    color_hex: str = Field("#888888", pattern=r"^#[0-9a-fA-F]{6}$")
    diameter: float = Field(1.75, gt=0, lt=5)
    net_weight_g: float = Field(1000, gt=0, le=50000)
    empty_spool_g: float = Field(250, ge=0, le=5000)
    remaining_g: float | None = Field(None, ge=0, le=50000)
    price: float = Field(0, ge=0)
    state: str = "sealed"
    location: str = Field("", max_length=130)
    note: str = Field("", max_length=500)
    color_hexes: list[str] | None = None
    lot_nr: str = Field("", max_length=60)
    extra: dict | None = None


class SpoolPatch(BaseModel):
    filament_id: int | None = None
    color_hexes: list[str] | None = None
    lot_nr: str | None = Field(None, max_length=60)
    extra: dict | None = None
    brand: str | None = Field(None, max_length=60)
    material: str | None = Field(None, min_length=1, max_length=30)
    color_name: str | None = Field(None, max_length=40)
    color_hex: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    diameter: float | None = Field(None, gt=0, lt=5)
    net_weight_g: float | None = Field(None, gt=0, le=50000)
    empty_spool_g: float | None = Field(None, ge=0, le=5000)
    remaining_g: float | None = Field(None, ge=0, le=50000)
    price: float | None = Field(None, ge=0)
    state: str | None = None
    location: str | None = Field(None, max_length=130)
    note: str | None = Field(None, max_length=500)


class AddIn(SpoolIn):
    count: int = Field(1, ge=1, le=100)


class LoadIn(BaseModel):
    printer_id: int
    slot: int | None = Field(None, ge=0, le=255)


class RemoveIn(BaseModel):
    how: str = Field("auto", max_length=10)  # "auto", "used" or "mistake"


class UnloadIn(BaseModel):
    location: str | None = Field(None, max_length=130)


class DryIn(BaseModel):
    hours: float | None = Field(None, gt=0, le=72)
    temp: int | None = Field(None, ge=30, le=120)


class WeighIn(BaseModel):
    gross_g: float = Field(ge=0, le=50000)


class UseIn(BaseModel):
    grams: float | None = Field(None, ge=-50000, le=50000)
    meters: float | None = Field(None, ge=-100000, le=100000)


class VendorIn(BaseModel):
    name: str | None = Field(None, max_length=60)
    empty_spool_g: float | None = Field(None, ge=0, le=5000)
    note: str | None = Field(None, max_length=500)
    extra: dict | None = None


class TypeIn(BaseModel):
    vendor: str | None = Field(None, max_length=60)
    name: str | None = Field(None, max_length=80)
    material: str | None = Field(None, max_length=30)
    color_name: str | None = Field(None, max_length=40)
    color_hex: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    color_hexes: list[str] | None = None
    multi_color: str | None = None
    density: float | None = Field(None, gt=0, le=20)
    diameter: float | None = Field(None, gt=0, lt=5)
    net_weight_g: float | None = Field(None, gt=0, le=50000)
    empty_spool_g: float | None = Field(None, ge=0, le=5000)
    price: float | None = Field(None, ge=0)
    extruder_temp: int | None = Field(None, ge=0, le=500)
    bed_temp: int | None = Field(None, ge=0, le=200)
    article_nr: str | None = Field(None, max_length=60)
    note: str | None = Field(None, max_length=500)
    extra: dict | None = None


class FromDbIn(BaseModel):
    id: str = Field(min_length=1, max_length=200)


class PlaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=130)
    parent: str = Field("", max_length=130)  # the place it sits in, e.g. "Garage" for "Shelf A"


class RenamePlaceIn(BaseModel):
    old: str = Field(max_length=130)
    new: str = Field(min_length=1, max_length=130)
    parent: str | None = Field(None, max_length=130)  # given: move it there too ("" = top level)


class OrderIn(BaseModel):
    names: list[str] = Field(max_length=200)


class MoveIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    location: str = Field("", max_length=130)


class FieldDef(BaseModel):
    key: str | None = Field(None, max_length=40)
    name: str = Field(max_length=40)
    kind: str = "text"
    entity: str = "spool"
    unit: str = Field("", max_length=12)
    choices: list[str] = Field(default_factory=list, max_length=30)


class FieldsIn(BaseModel):
    fields: list[FieldDef] = Field(max_length=30)


class ImportIn(BaseModel):
    url: str = Field(min_length=3, max_length=300)


class TargetIn(BaseModel):
    material: str = Field(min_length=1, max_length=30)
    color_name: str = Field("", max_length=40)
    min_spools: int = Field(ge=0, le=1000)


class UsageItem(BaseModel):
    spool_id: int | None = None
    grams: float = Field(ge=0, le=50000)
    material: str | None = None


class UsageIn(BaseModel):
    items: list[UsageItem]


class SettingsIn(BaseModel):
    low_g: float | None = Field(None, ge=0, le=5000)
    default_price_per_kg: float | None = Field(None, ge=0)
    currency: str | None = Field(None, max_length=8)
    kwh_price: float | None = Field(None, ge=0)
    printer_watts: float | None = Field(None, ge=0, le=5000)
    places: bool | None = None


def create_router(app, db, manager, data_dir: Path | None = None) -> APIRouter:
    svc = FilamentService(db, manager)
    app.state.filament = svc
    manager.events.subscribe(svc.on_event)
    fdb = FilamentDB(Path(data_dir or "data"))
    svc.filament_db = fdb

    async def ticker():
        while True:
            await asyncio.sleep(TICK_S)
            try:
                svc.tick()
            except Exception:  # noqa: BLE001
                log.exception("filament tick failed")

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        queue = getattr(app.state, "queue", None)
        if queue is not None and hasattr(queue, "add_matcher"):
            queue.add_matcher(svc.match)
        svc.tick()
        task = asyncio.create_task(ticker())
        yield
        task.cancel()

    r = APIRouter(prefix="/api/filament", lifespan=lifespan)

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def check_state(state):
        if state is not None and state not in STATES:
            raise HTTPException(400, tr("Unknown state"))

    @r.get("/overview")
    def overview():
        spools = svc.list_spools()
        return {"summary": svc.summary(), "to_fetch": svc.to_fetch(), "stock": svc.stock(),
                "printers": svc.printers_overview(), "settings": svc.settings(),
                "drying": [s for s in spools if s["state"] == "drying"],
                "needs_drying": [s for s in spools if s["needs_drying"]]}

    @r.get("/materials")
    def list_materials():
        return materials.as_list()

    @r.get("/spools")
    def spools(include_empty: bool = False, only_empty: bool = False):
        return svc.list_spools(include_empty, only_empty)

    @r.post("/spools", status_code=201)
    def add(s: AddIn):
        check_state(s.state)
        if s.filament_id:
            data = s.model_dump(exclude={"count"}, exclude_unset=True)
        else:
            data = s.model_dump(exclude={"count"})
            data["material"] = data["material"].strip()
            if not data["material"]:
                raise HTTPException(400, tr("Choose a material"))
        if data.get("remaining_g") is None:
            data.pop("remaining_g", None)
        ids = guard(svc.add, data, s.count)
        return [svc.get(i) for i in ids]

    @r.get("/spools/{sid}")
    def get(sid: int):
        s = svc.get(sid)
        if not s:
            raise HTTPException(404, tr("Spool not found"))
        return s

    @r.patch("/spools/{sid}")
    def update(sid: int, s: SpoolPatch):
        check_state(s.state)
        guard(svc.update, sid, s.model_dump(exclude_none=True))
        return svc.get(sid)

    @r.delete("/spools/{sid}", status_code=204)
    def delete(sid: int):
        svc.delete(sid)

    @r.post("/spools/{sid}/remove")
    async def remove(sid: int, b: RemoveIn):
        was = guard(svc.remove, sid, b.how)
        if was["printer_id"] and not was["slot"]:  # Klipper's active spool is gone
            await klipper.set_active_spool(manager, was["printer_id"], None)
        return {"ok": True, "kept": was["kept"], "spool": svc.get(sid)}

    @r.post("/spools/{sid}/load")
    async def load(sid: int, b: LoadIn):
        guard(svc.load, sid, b.printer_id, b.slot)
        out = svc.get(sid)
        if not b.slot:  # Klipper's one active spool is the first tool
            out["klipper"] = await klipper.set_active_spool(manager, b.printer_id, sid)
        return out

    @r.post("/spools/{sid}/unload")
    async def unload(sid: int, b: UnloadIn):
        before = svc.get(sid)
        guard(svc.unload, sid, b.location)
        if before and before["printer_id"] and not before["slot"]:
            await klipper.set_active_spool(manager, before["printer_id"], None)
        return svc.get(sid)

    @r.get("/spools/{sid}/history")
    def history(sid: int):
        return svc.history(sid)

    @r.post("/spools/{sid}/use")
    def use(sid: int, b: UseIn):
        if (b.grams is None) == (b.meters is None):
            raise HTTPException(400, tr("Send grams or meters"))
        guard(svc.use, sid, b.grams, None if b.meters is None else b.meters * 1000)
        svc._changed()
        return svc.get(sid)

    @r.post("/spools/{sid}/restore")
    def restore(sid: int):
        guard(svc.restore, sid)
        return svc.get(sid)

    @r.post("/spools/move")
    def move(b: MoveIn):
        for sid in b.ids:
            row = svc.get(sid)
            if not row:
                continue
            if row["state"] == "loaded":
                guard(svc.unload, sid, b.location.strip())
            else:
                guard(svc.update, sid, {"location": b.location.strip()})
        if b.location.strip():
            svc.catalog.add_location(b.location)
        return {"ok": True}

    # ---- catalog: makers, filament types, places, own fields --------------------
    cat = svc.catalog

    @r.get("/catalog")
    def catalog():
        return {"vendors": cat.vendors(), "types": cat.products(), "places": cat.locations(), "fields": cat.fields(),
                "db": fdb.status()}

    @r.post("/vendors", status_code=201)
    def add_vendor(b: VendorIn):
        return cat.vendor(guard(cat.save_vendor, None, b.model_dump(exclude_unset=True)))

    @r.patch("/vendors/{vid}")
    def patch_vendor(vid: int, b: VendorIn):
        guard(cat.save_vendor, vid, b.model_dump(exclude_unset=True))
        return cat.vendor(vid)

    @r.delete("/vendors/{vid}", status_code=204)
    def delete_vendor(vid: int):
        cat.delete_vendor(vid)

    def type_fields(b: TypeIn) -> dict:
        d = b.model_dump(exclude_unset=True)
        if "extra" in d:
            d["extra"] = guard(cat.clean_extra, "filament", d["extra"])
        return d

    @r.post("/types", status_code=201)
    def add_type(b: TypeIn):
        return cat.product(guard(cat.save_product, None, type_fields(b)))

    @r.patch("/types/{fid}")
    def patch_type(fid: int, b: TypeIn):
        guard(cat.save_product, fid, type_fields(b))
        return cat.product(fid)

    @r.delete("/types/{fid}", status_code=204)
    def delete_type(fid: int):
        cat.delete_product(fid)

    @r.get("/search")
    def search(q: str = "", diameter: float | None = None):
        """Filament types for the add-spool form: your own first, then the community database."""
        prods = cat.products()
        keys = [search_key(p["vendor"] or "", p["name"], p["material"], p["color_name"], p["article_nr"]) for p in prods]
        m = Matcher(q, {w for k in keys for w in words(k.replace("\x1f", " "))})
        scored = [(m.score(k), i) for i, k in enumerate(keys)] if m.want else []
        own = [prods[i] for s, i in sorted((x for x in scored if x[0] is not None), key=lambda x: (-x[0], x[1]))]
        fdb.refresh_if_old()
        known = {p["external_id"] for p in own if p.get("external_id")}
        db_hits = [h for h in fdb.search(q, 50, diameter) if h["id"] not in known] if len(q.strip()) >= 2 else []
        return {"own": own[:20], "db": db_hits, "db_status": fdb.status()}

    @r.get("/makers")
    def makers():
        """Brands for the add-spool form: the ones you use first (with your spool count), then the community database."""
        fdb.refresh_if_old()
        own: dict[str, dict] = {}
        for v in cat.vendors():
            own[v["name"].lower()] = {"name": v["name"], "spools": v.get("spools") or 0, "own": True}
        for s in db.query("SELECT brand, COUNT(*) AS n FROM filament_spools WHERE brand != '' AND state != 'empty' "
                          "GROUP BY brand COLLATE NOCASE"):
            o = own.setdefault(s["brand"].lower(), {"name": s["brand"], "spools": 0, "own": True})
            o["spools"] = max(o["spools"], s["n"])
        mine = sorted(own.values(), key=lambda x: (-x["spools"], x["name"].lower()))
        # every maker in the community database plus brands people know (brands.py), once each:
        # "3DXTech" and "3DX Tech" or "Bambu Lab" and "BambuLab" are the same brand
        key = lambda n: normalize(n).replace(" ", "")  # noqa: E731
        seen = {key(o["name"]) for o in own.values()}
        rest = []
        for n in sorted([*fdb.makers(), *KNOWN], key=str.lower):
            if key(n) not in seen:
                seen.add(key(n))
                rest.append({"name": n, "spools": 0, "own": False})
        return {"makers": mine + rest, "db_status": fdb.status()}

    @r.get("/makers/info")
    def maker_info(name: str):
        """What the brand makes (community database), plus your own last spool of it, to fill in the form."""
        out = fdb.maker_info(name)
        vid = cat.vendor_id(name, create=False)
        v = cat.vendor(vid) if vid else None
        if v and v.get("empty_spool_g") is not None:
            out["empty_spool_g"] = v["empty_spool_g"]
        last = db.one("SELECT material, net_weight_g, empty_spool_g, diameter FROM filament_spools WHERE brand = ? "
                      "COLLATE NOCASE ORDER BY id DESC LIMIT 1", (name.strip(),))
        if last:
            out["last"] = dict(last)
        return out

    @r.post("/types/from-db", status_code=201)
    def type_from_db(b: FromDbIn):
        r_ = db.one("SELECT id FROM filament_products WHERE external_id = ?", (b.id,))
        if r_:
            return cat.product(r_["id"])
        item = fdb.get(b.id)
        if not item:
            raise HTTPException(404, tr("Filament type not found"))
        vid = cat.vendor_id(item["maker"])
        v = cat.vendor(vid) if vid else None
        if v and v["empty_spool_g"] is None and item.get("spool_weight"):
            cat.save_vendor(vid, {"empty_spool_g": item["spool_weight"]})
        fid = cat.save_product(None, {
            "vendor_id": vid, "material": item["material"] or "PLA", "color_name": item["name"],
            "color_hex": item["color_hex"] or "#888888", "color_hexes": item["color_hexes"], "multi_color": item["multi_color"],
            "density": item["density"], "diameter": item["diameter"], "net_weight_g": item["weight"] or 1000,
            "empty_spool_g": item.get("spool_weight"), "extruder_temp": item.get("extruder_temp"),
            "bed_temp": item.get("bed_temp"), "external_id": item["id"]})
        return cat.product(fid)

    @r.get("/places")
    def places():
        return cat.locations()

    @r.post("/places", status_code=201)
    def add_place(b: PlaceIn):
        return guard(cat.add_location, b.name, b.parent)

    @r.put("/places/rename")
    def rename_place(b: RenamePlaceIn):
        guard(cat.rename_location, b.old, b.new, b.parent)
        return cat.locations()

    @r.put("/places/order")
    def order_places(b: OrderIn):
        cat.order_locations([n for n in b.names if n.strip()])
        return cat.locations()

    @r.delete("/places")
    def delete_place(name: str):
        cat.delete_location(name)
        return cat.locations()

    @r.put("/fields")
    def put_fields(b: FieldsIn):
        return cat.save_fields([f.model_dump() for f in b.fields])

    # ---- in and out ------------------------------------------------------------
    @r.get("/export.csv")
    def export_csv():
        return Response(transfer.export_csv(svc), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="spools-{time.strftime("%Y-%m-%d")}.csv"'})

    @r.get("/export.json")
    def export_json():
        return Response(transfer.json_dump(svc), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="filament-{time.strftime("%Y-%m-%d")}.json"'})

    @r.post("/import/spoolman")
    async def import_spoolman(b: ImportIn):
        try:
            data = await transfer.fetch_spoolman(b.url)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return guard(transfer.import_spoolman, svc, data)

    @r.post("/connect")
    def connect(request: Request):
        """A key for Klipper/OctoPrint/Home Assistant, put in the address they use as their Spoolman."""
        keys = getattr(app.state, "api_keys", None)
        if keys is None:
            raise HTTPException(404, tr("Not available"))
        key = keys.create(tr("Spool sync (Klipper, OctoPrint)"), "write")
        return {"key": key["key"], "path": f"/spoolman/{key['key']}", "key_id": key["id"]}

    @r.post("/spools/{sid}/dry")
    def dry(sid: int, b: DryIn):
        guard(svc.start_drying, sid, b.hours, b.temp)
        return svc.get(sid)

    @r.post("/spools/{sid}/dry-done")
    def dry_done(sid: int):
        guard(svc.finish_drying, sid)
        return svc.get(sid)

    @r.post("/spools/{sid}/weigh")
    def weigh(sid: int, b: WeighIn):
        guard(svc.weigh, sid, b.gross_g)
        return svc.get(sid)

    @r.post("/spools/{sid}/empty")
    def empty(sid: int):
        guard(svc.set_state, sid, "empty")
        return svc.get(sid)

    @r.put("/targets")
    def target(b: TargetIn):
        svc.set_target(b.material.strip(), b.color_name.strip(), b.min_spools)
        return svc.stock()

    @r.get("/jobs/{job_id}/usage")
    def usage(job_id: int):
        return {"meta": svc.job_meta(job_id), "usage": svc.usage(job_id)}

    @r.put("/jobs/{job_id}/usage")
    def set_usage(job_id: int, b: UsageIn):
        guard(svc.set_usage, job_id, [i.model_dump() for i in b.items])
        return {"meta": svc.job_meta(job_id), "usage": svc.usage(job_id)}

    @r.get("/settings")
    def get_settings():
        return svc.settings()

    @r.put("/settings")
    def put_settings(b: SettingsIn):
        svc.prefs.update(b.model_dump(exclude_none=True))
        svc._changed()
        return svc.settings()

    return r
