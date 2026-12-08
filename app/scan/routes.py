"""/api/scan/...: what to offer after scanning a printer's or a storage place's QR code.

- ``GET /api/scan/printers/{pid}/fill``: "I put red PLA in". The filament on the shelf, one entry per kind
  (material + colour), each with the spool that was most likely taken (``pick``) and the others to choose from.
  For a printer with an AMS, the slot whose reported filament matches (``slot``).
- ``GET /api/scan/places/{id}``: the spools in a place (and the places inside it), and the spools that could be put
  there (in a printer first).
"""
from __future__ import annotations

import re

from fastapi import APIRouter, FastAPI, HTTPException

from ..filament.service import EXTERNAL_SLOT, slot_label
from . import da  # noqa: F401 - registers the Danish texts
from ..i18n import tr

SEP = " › "  # between the levels of a nested place ("Garage › Shelf A")
# Which spool did they most likely take? One that is already open (the smallest first, to use it up), then one
# from the dryer, then the oldest sealed one.
RANK = {"opened": 0, "dried": 0, "drying": 1, "sealed": 2}


def pick_key(s: dict):
    return (RANK.get(s["state"], 3), s["remaining_g"] if RANK.get(s["state"]) == 0 else 0, s["created_at"], s["id"])


def kind_key(s: dict) -> tuple[str, str]:
    return ((s["material"] or "").strip().lower(), ((s["color_name"] or "").strip() or s["color_hex"]).lower())


def _rgb(h: str) -> tuple[int, int, int] | None:
    h = (h or "").lstrip("#")[:6]
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return None


def close_colour(a: str, b: str) -> bool:
    x, y = _rgb(a), _rgb(b)
    return bool(x and y) and sum((p - q) ** 2 for p, q in zip(x, y)) ** 0.5 < 70


def kinds(spools: list[dict]) -> list[dict]:
    """The spools on the shelf grouped by material + colour, most likely kinds first."""
    groups: dict[tuple, list[dict]] = {}
    for s in spools:
        if s["state"] in RANK:
            groups.setdefault(kind_key(s), []).append(s)
    out = []
    for g in groups.values():
        g.sort(key=pick_key)
        p = g[0]
        out.append({"key": "|".join(kind_key(p)), "material": p["material"], "color_name": p["color_name"],
                    "color_hex": p["color_hex"], "color_hexes": p.get("color_hexes") or [], "count": len(g),
                    "pick": p, "others": g[1:]})
    out.sort(key=lambda k: (RANK.get(k["pick"]["state"], 3) != 0, -k["count"], k["material"].lower(), (k["color_name"] or "").lower()))
    return out


# Printers whose adapter can't tell how many spools they hold: the model name says it (multi-material units, tool changers)
MULTI = [(re.compile(p, re.I), n) for p, n in (
    (r"mmu", 5),             # Prusa MK3/MK4/Core One with MMU2S/MMU3
    (r"\bxl\b", 5),           # Prusa XL, up to five tools
    (r"\bcfs\b|\bk2\b", 4),    # Creality K2 with CFS
    (r"canvas", 4),          # Elegoo Centauri Carbon 2 with CANVAS
)]


def slot_numbers(p: dict, extra: dict, loaded: list[dict]) -> list[int]:
    """The slots a spool can go in. Bambu: the external holder plus each AMS slot the printer reports (none without
    an AMS). Others: one, or what the model name tells, plus any slot a spool already sits in."""
    used = {s["slot"] or 0 for s in loaded}
    if p["kind"] == "bambu":
        units = extra.get("ams_units") or [{"unit": u, "slots": 4} for u in sorted({a["unit"] for a in extra.get("ams") or []})]
        nums = [u["unit"] * 4 + i for u in units for i in range(min(4, u["slots"]))]
        return [EXTERNAL_SLOT] + sorted(set(nums) | (used - {EXTERNAL_SLOT}))
    n = next((n for rx, n in MULTI if rx.search(p.get("model") or "")), 1)
    return sorted(set(range(n)) | used)


def in_place(location: str, name: str) -> bool:
    loc, name = (location or "").lower(), name.lower()
    return loc == name or loc.startswith(name + SEP.lower())


def create_router(app: FastAPI) -> APIRouter:
    r = APIRouter(prefix="/api/scan", tags=["scan"])

    def filament():
        svc = getattr(app.state, "filament", None)
        if svc is None:
            raise HTTPException(404, tr("Filament is switched off"))
        return svc

    @r.get("/printers/{pid}/fill")
    def fill(pid: int):
        svc = filament()
        p = svc.db.get_printer(pid)
        if not p:
            raise HTTPException(404, tr("Printer not found"))
        spools = svc.list_spools()
        loaded = [s for s in spools if s["state"] == "loaded" and s["printer_id"] == pid]
        rt = getattr(svc.manager, "printers", {}).get(pid)
        ams = ((rt.state.extra or {}).get("ams") or []) if rt else []
        nums = slot_numbers(p, (rt.state.extra or {}) if rt else {}, loaded)
        slots = []
        for n in nums:
            a = next((x for x in ams if x["unit"] * 4 + x["slot"] == n), None)
            slots.append({"slot": n, "label": slot_label(n, p["kind"]),
                          "spool": next((s for s in loaded if (s["slot"] or 0) == n), None),
                          "ams": {"type": a.get("type", ""), "color": a.get("color", "")} if a else None})
        out = kinds(spools)
        for k in out:
            # the AMS already tells what is in each slot: the slot showing this filament is where it went
            match = [s for s in slots if s["ams"] and (s["ams"]["type"] or "").lower().startswith(k["material"].lower()[:3])
                     and close_colour(s["ams"]["color"], k["color_hex"])]
            empty = [s for s in match if not s["spool"]]
            k["slot"] = (empty or match or [{"slot": None}])[0]["slot"]
        return {"printer": {"id": p["id"], "name": p["name"], "kind": p["kind"]}, "slots": slots, "kinds": out}

    @r.get("/places/{place_id}")
    def place(place_id: int):
        svc = filament()
        row = svc.db.one("SELECT id, name FROM filament_locations WHERE id = ?", (place_id,))
        if not row:
            raise HTTPException(404, tr("Place not found"))
        spools = svc.list_spools()
        here = [s for s in spools if s["state"] != "loaded" and in_place(s["location"], row["name"])]
        here.sort(key=lambda s: (s["location"].lower() != row["name"].lower(), s["location"].lower(), kind_key(s), pick_key(s)))
        elsewhere = [s for s in spools if s not in here]
        elsewhere.sort(key=lambda s: (s["state"] != "loaded", (s["printer_name"] or s["location"] or "~").lower(), kind_key(s)))
        return {"place": {"id": row["id"], "name": row["name"]}, "spools": here, "elsewhere": elsewhere,
                "grams": round(sum(s["remaining_g"] for s in here))}

    return r
