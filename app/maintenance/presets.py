"""Recommended maintenance per printer family.

Intervals follow the makers' maintenance guides (Bambu Lab wiki "basic maintenance", Prusa and Voron docs) and are
set for a printer that prints most days; a light hobby user simply sees the reminders later. Every task can be
edited, and the UI says these are suggestions. Texts are English; Danish is in ``da.py``.

A task is due when ANY of its intervals has passed since it was last done:
``hours`` = print hours, ``jobs`` = prints started, ``days`` = calendar days.
"""
from __future__ import annotations

import re

# key -> (name, how, hours, jobs, days)
TASKS: dict[str, tuple[str, str, float | None, int | None, int | None]] = {
    "plate": ("Wash the build plate",
              "Warm water and dish soap, rinse and let it dry. Fingerprints are the most common reason prints come loose.",
              None, 25, 21),
    "nozzle": ("Check the nozzle and hotend",
               "Look for filament leaking around the nozzle, a worn tip or a partial clog. Hardened nozzles last longer with CF/GF filament.",
               300, None, None),
    "wiper": ("Check the nozzle wiper",
              "Remove filament bits from the wiper and check that it sits flat. Replace it when it is torn.",
              100, None, 30),
    "carbon_rods": ("Clean the X-axis carbon rods",
                    "Wipe with a dry, lint-free cloth (or a little isopropyl alcohol). Never put oil or grease on carbon rods.",
                    200, None, 30),
    "yz_rods": ("Clean and oil the Y and Z rods",
                "Wipe off dust, then add a thin layer of the oil from the accessory box to protect against rust.",
                500, None, 90),
    "lead_screws": ("Clean and grease the Z lead screws",
                    "Wipe off old grease and dust, then add a little fresh grease and move the bed up and down.",
                    None, None, 90),
    "extruder": ("Clean the extruder gears",
                 "Brush filament dust out of the extruder gears. More often with CF/GF or soft filament.",
                 200, None, 30),
    "fans": ("Clean the fans",
             "Blow dust out of the hotend, part-cooling and chamber fans, and check that they spin freely.",
             200, None, 60),
    "cutter": ("Check the filament cutter",
               "Check the blade after 3-5 spools. Replace it if filament changes start to fail.",
               500, None, None),
    "carbon_filter": ("Replace the carbon air filter",
                      "Bambu suggests every 3 months when printing about 8 hours a day, monthly for production.",
                      None, None, 90),
    "rails": ("Clean and lubricate the linear rails",
              "Wipe the rails and add a few drops of light oil or grease to the carriages.",
              300, None, 90),
    "smooth_rods": ("Clean and lubricate the smooth rods",
                    "Wipe the rods and add a thin layer of grease to the bearings.",
                    300, None, 90),
    "belts": ("Check belt tension",
              "Pluck the belts: both sides should sound the same and not flap. Re-tension if prints show ringing or layer shifts.",
              300, None, 90),
    "frame": ("Check screws, cables and frame",
              "Tighten loose screws and check that no cable rubs or is pinched where it moves.",
              500, None, 180),
    "ptfe": ("Check the PTFE tube",
             "Look for a worn or burned end and gaps at the fittings. Cut a clean end or replace it.",
             1000, None, None),
}

FAMILIES: dict[str, dict] = {
    "bambu_corexy": {"label": "Bambu Lab X1 / P1",
                     "tasks": ["plate", "wiper", "carbon_rods", "yz_rods", "lead_screws", "extruder", "fans", "nozzle", "cutter"]},
    "bambu_rails": {"label": "Bambu Lab P2 / H2",
                    "tasks": ["plate", "wiper", "rails", "lead_screws", "extruder", "fans", "nozzle", "cutter"]},
    "bambu_a1": {"label": "Bambu Lab A1 / A1 mini",
                 "tasks": ["plate", "wiper", "rails", "lead_screws", "belts", "extruder", "fans", "nozzle", "cutter"]},
    "prusa": {"label": "Prusa",
              "tasks": ["plate", "smooth_rods", "belts", "extruder", "fans", "nozzle", "frame"]},
    "klipper": {"label": "Klipper / Voron",
                "tasks": ["plate", "rails", "belts", "extruder", "fans", "nozzle", "frame", "ptfe"]},
    "generic": {"label": "Other printers",
                "tasks": ["plate", "belts", "smooth_rods", "extruder", "fans", "nozzle", "frame"]},
}

FILTER_MODELS = ("x1", "p1s", "p2s", "h2")  # Bambu printers with a carbon air filter


def family(kind: str, model: str) -> str:
    m = re.sub(r"[\s_-]+", " ", (model or "").lower()).strip()
    if kind == "bambu" or m.startswith(("bambu", "x1", "p1", "p2", "a1", "h2")):
        m = m.replace("bambu lab", "").replace("bambu", "").strip()
        if m.startswith("a1"):
            return "bambu_a1"
        if m.startswith(("p2", "h2")):
            return "bambu_rails"
        return "bambu_corexy"
    if kind == "prusalink" or "prusa" in m or m.startswith(("mk3", "mk4", "core one", "mini", "xl")):
        return "prusa"
    if kind == "moonraker" or "voron" in m:
        return "klipper"
    return "generic"


def recommended(kind: str, model: str) -> list[dict]:
    """The recommended tasks for a printer, as dicts ready to insert."""
    fam = family(kind, model)
    keys = list(FAMILIES[fam]["tasks"])
    m = (model or "").lower()
    if fam.startswith("bambu") and any(x in m for x in FILTER_MODELS):
        keys.append("carbon_filter")
    return [task(k) for k in keys]


def task(key: str) -> dict:
    name, how, hours, jobs, days = TASKS[key]
    return {"preset": key, "name": name, "how": how, "every_hours": hours, "every_jobs": jobs, "every_days": days}
