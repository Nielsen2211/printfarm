"""Material defaults: density for length->weight, drying temperature/time and how long an
opened spool stays dry. Values are common manufacturer recommendations; the user can override
temperature and time per drying run."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Material:
    name: str
    density: float       # g/cm3
    dry_temp: int        # degrees C
    dry_hours: float
    dry_days: int        # days an opened spool stays fine before it should be dried again


MATERIALS: dict[str, Material] = {m.name: m for m in [
    Material("PLA", 1.24, 50, 6, 45),
    Material("PLA+", 1.24, 50, 6, 45),
    Material("PLA-CF", 1.29, 55, 6, 30),
    Material("Silk PLA", 1.24, 50, 6, 30),
    Material("PETG", 1.27, 65, 6, 21),
    Material("PETG-CF", 1.30, 65, 8, 14),
    Material("ABS", 1.04, 80, 4, 30),
    Material("ASA", 1.07, 80, 4, 30),
    Material("TPU", 1.21, 55, 8, 5),
    Material("PA", 1.14, 80, 12, 2),
    Material("PA-CF", 1.20, 80, 12, 2),
    Material("PC", 1.20, 80, 8, 5),
    Material("PVA", 1.23, 50, 8, 2),
    Material("HIPS", 1.04, 70, 4, 30),
]}

DEFAULT = Material("", 1.24, 55, 6, 30)


def get(name: str | None) -> Material:
    if not name:
        return DEFAULT
    key = name.strip().upper()
    for m in MATERIALS.values():
        if m.name.upper() == key:
            return m
    # "PLA Basic", "PETG HF", "PLA Matte" ... -> best prefix match
    best = None
    for m in MATERIALS.values():
        if key.startswith(m.name.upper()) and (best is None or len(m.name) > len(best.name)):
            best = m
    return best or DEFAULT


def length_to_grams(length_mm: float, material: str | None = None, diameter: float = 1.75) -> float:
    area_mm2 = math.pi * (diameter / 2) ** 2
    return length_mm * area_mm2 / 1000 * get(material).density


def as_list() -> list[dict]:
    return [asdict(m) for m in MATERIALS.values()]
