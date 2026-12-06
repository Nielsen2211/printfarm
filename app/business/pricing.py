"""Price calculator (pure): what a print job costs you, and what to charge the customer.

Everything is per job: ``qty`` units, printed ``units_per_plate`` at a time. Filament and print time scale
with the number of units (a half-full last plate takes about half the time); hands-on time per plate counts
whole plates. Prices are worked out excluding VAT; VAT is added on top.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields

# Default rates. The owner changes them under "Rates" in the calculator (settings "pricing.*").
DEFAULT_RATES = {
    "hourly_rate": 300.0,             # your own time, per hour
    "machine_per_hour": 3.0,          # wear, spare parts and paying off the printer, per print hour
    "setup_minutes_per_plate": 5.0,   # start the print, take the plate off
    "finish_minutes_per_unit": 0.0,   # cleaning, support removal, packing per piece
    "failure_pct": 10.0,              # extra material and machine time for failed prints
    "markup_pct": 40.0,               # profit on top of the cost
    "setup_fee": 0.0,                 # one-off per job: file prep, slicing, test print
    "vat_pct": 25.0,                  # Danish moms
    "round_to": 1.0,                  # round the price per piece up to this (0 = no rounding)
    "min_price": 0.0,                 # smallest price for a job, excl. VAT
}

TIER_QTYS = (1, 5, 10, 25, 50, 100, 250, 500, 1000)


@dataclass
class Rates:
    hourly_rate: float = 300.0
    machine_per_hour: float = 3.0
    setup_minutes_per_plate: float = 5.0
    finish_minutes_per_unit: float = 0.0
    failure_pct: float = 10.0
    markup_pct: float = 40.0
    setup_fee: float = 0.0
    vat_pct: float = 25.0
    round_to: float = 1.0
    min_price: float = 0.0
    kwh_price: float = 2.5
    printer_watts: float = 120.0

    @classmethod
    def from_dict(cls, d: dict) -> "Rates":
        names = {f.name for f in fields(cls)}
        return cls(**{k: float(v) for k, v in d.items() if k in names and v is not None})


@dataclass
class Job:
    qty: int = 1
    units_per_plate: int = 1
    plate_minutes: float = 0.0      # print time of one full plate
    filament_g: float = 0.0         # filament for one full plate
    price_per_kg: float = 180.0
    extra_per_unit: float = 0.0     # bought parts per piece: magnets, screws, bags
    # None = use the rate
    finish_minutes_per_unit: float | None = None
    setup_fee: float | None = None
    markup_pct: float | None = None
    private: bool = False           # private customer: round the price incl. VAT


def _round_up(v: float, step: float) -> float:
    if step <= 0:
        return round(v, 2)
    # a tiny tolerance so 24.000000001 does not become 25
    return round(math.ceil(v / step - 1e-9) * step, 2)


def calculate(job: Job, rates: Rates, tiers: bool = True) -> dict:
    """Cost breakdown and price for a job. Amounts in the owner's currency, rounded to 2 decimals."""
    qty = max(1, int(job.qty))
    upp = max(1, int(job.units_per_plate))
    plates = math.ceil(qty / upp)
    share = qty / upp  # plates' worth of filament and time
    print_h = share * max(0.0, job.plate_minutes) / 60
    grams = share * max(0.0, job.filament_g)
    finish_min = rates.finish_minutes_per_unit if job.finish_minutes_per_unit is None else job.finish_minutes_per_unit
    setup_fee = rates.setup_fee if job.setup_fee is None else job.setup_fee
    markup_pct = rates.markup_pct if job.markup_pct is None else job.markup_pct
    hands_on_min = plates * rates.setup_minutes_per_plate + qty * max(0.0, finish_min)

    filament = grams / 1000 * max(0.0, job.price_per_kg)
    energy = print_h * rates.printer_watts / 1000 * rates.kwh_price
    machine = print_h * rates.machine_per_hour
    failures = (filament + energy + machine) * rates.failure_pct / 100
    labour = hands_on_min / 60 * rates.hourly_rate
    extras = qty * max(0.0, job.extra_per_unit)
    setup = max(0.0, setup_fee)
    cost = filament + energy + machine + failures + labour + extras + setup
    markup = cost * markup_pct / 100
    raw = cost + markup

    vat = rates.vat_pct / 100
    # round the price per piece the customer sees: incl. VAT for private customers, excl. VAT for businesses
    if job.private:
        unit_incl = _round_up(raw / qty * (1 + vat), rates.round_to)
        unit = unit_incl / (1 + vat)
    else:
        unit = _round_up(raw / qty, rates.round_to)
    total = unit * qty
    min_applied = False
    if rates.min_price > 0 and total < rates.min_price:
        total, unit, min_applied = rates.min_price, rates.min_price / qty, True
    total_vat = total * vat
    breakdown = [
        {"key": "filament", "label": "Filament", "amount": filament, "detail": {"g": grams, "per_kg": job.price_per_kg}},
        {"key": "energy", "label": "Electricity", "amount": energy, "detail": {"kwh": print_h * rates.printer_watts / 1000}},
        {"key": "machine", "label": "Machine time", "amount": machine, "detail": {"hours": print_h}},
        {"key": "failures", "label": "Failed prints", "amount": failures, "detail": {"pct": rates.failure_pct}},
        {"key": "labour", "label": "Your time", "amount": labour, "detail": {"minutes": hands_on_min}},
        {"key": "extras", "label": "Parts", "amount": extras, "detail": {}},
        {"key": "setup", "label": "Setup", "amount": setup, "detail": {}},
    ]
    for b in breakdown:
        b["amount"] = round(b["amount"], 2)
    out = {
        "qty": qty,
        "plates": plates,
        "print_hours": round(print_h, 2),
        "filament_g": round(grams, 1),
        "hands_on_minutes": round(hands_on_min, 1),
        "breakdown": [b for b in breakdown if b["amount"] or b["key"] in ("filament", "energy", "machine", "labour")],
        "cost": round(cost, 2),
        "cost_per_unit": round(cost / qty, 4),
        "markup_pct": markup_pct,
        "profit": round(total - cost, 2),
        "margin_pct": round(100 * (total - cost) / total, 1) if total else 0.0,
        "unit_price": round(unit, 4),
        "unit_price_incl_vat": round(unit * (1 + vat), 2),
        "total": round(total, 2),
        "vat_pct": rates.vat_pct,
        "vat": round(total_vat, 2),
        "total_incl_vat": round(total + total_vat, 2),
        "min_price_applied": min_applied,
        "job": asdict(job),
    }
    if tiers:
        qs = sorted({q for q in TIER_QTYS if q != qty} | {qty})
        out["tiers"] = []
        for q in qs:
            r = calculate(Job(**{**asdict(job), "qty": q}), rates, tiers=False)
            out["tiers"].append({"qty": q, "unit_price": r["unit_price"], "unit_price_incl_vat": r["unit_price_incl_vat"],
                                 "total": r["total"], "margin_pct": r["margin_pct"], "current": q == qty})
    return out
