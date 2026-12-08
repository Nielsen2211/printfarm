"""The owner's own slicer settings on top of OrcaSlicer's presets: the simple choices in the slice dialog
(supports, infill, walls, brim), the folded "More settings" list, any other OrcaSlicer setting by its key, and
saved setting sets ("my settings") the owner can reuse.

``SETTINGS`` is the one list of the settings the dialog shows. The browser gets it from
``GET /api/slicer/tuning`` and shows the English labels through ``t()``; ``tests/test_slicer.py`` checks every
label has Danish in ``static/lang/da/slicer.js``.

Values are kept as the owner typed them ({key: "text"}) and turned into OrcaSlicer preset values by
``overrides()``: process settings are plain strings, filament and printer settings are one-item lists.
"""
from __future__ import annotations

import re
import secrets

from ..i18n import tr

SUPPORTS = ("off", "auto", "everywhere")
BRIMS = ("auto", "on", "off")
KEY = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
MAX_VALUE = 300
MAX_PROFILES = 50

INFILL_PATTERNS = ("grid", "rectilinear", "alignedrectilinear", "line", "cubic", "triangles", "tri-hexagon",
                   "gyroid", "honeycomb", "adaptivecubic", "lightning", "3dhoneycomb", "crosshatch", "concentric")
TOP_PATTERNS = ("monotonic", "monotonicline", "rectilinear", "alignedrectilinear", "concentric", "hilbertcurve",
                "archimedeanchords", "octagramspiral")

# key, where it goes (process | filament | machine), group, English label, kind, details
#   kind: int | float | bool | choice;  details: min, max, unit, choices [(value, label)]
_S = [
    # Quality
    ("layer_height", "process", "Quality", "Layer height", "float", {"min": 0.02, "max": 1.2, "unit": "mm"}),
    ("initial_layer_print_height", "process", "Quality", "First layer height", "float",
     {"min": 0.05, "max": 1.2, "unit": "mm"}),
    ("seam_position", "process", "Quality", "Seam", "choice",
     {"choices": [("aligned", "Aligned"), ("nearest", "Nearest"), ("back", "At the back"), ("random", "Random")]}),
    ("ironing_type", "process", "Quality", "Ironing", "choice",
     {"choices": [("no ironing", "Off"), ("top", "Top surfaces"), ("topmost", "Topmost surface only"),
                  ("solid", "All solid layers")]}),
    # Walls and surfaces
    ("top_shell_layers", "process", "Walls and surfaces", "Top layers", "int", {"min": 0, "max": 100}),
    ("bottom_shell_layers", "process", "Walls and surfaces", "Bottom layers", "int", {"min": 0, "max": 100}),
    ("top_surface_pattern", "process", "Walls and surfaces", "Top surface pattern", "choice",
     {"choices": [(p, p) for p in TOP_PATTERNS]}),
    ("only_one_wall_top", "process", "Walls and surfaces", "Only one wall on top surfaces", "bool", {}),
    ("detect_thin_wall", "process", "Walls and surfaces", "Print thin walls", "bool", {}),
    ("fuzzy_skin", "process", "Walls and surfaces", "Fuzzy skin", "choice",
     {"choices": [("none", "Off"), ("external", "Outside walls"), ("all", "All walls"),
                  ("allwalls", "All walls and holes")]}),
    # Infill
    ("sparse_infill_pattern", "process", "Infill", "Infill pattern", "choice",
     {"choices": [(p, p) for p in INFILL_PATTERNS]}),
    # Supports
    ("support_type", "process", "Supports", "Support style", "choice",
     {"choices": [("tree(auto)", "Tree"), ("normal(auto)", "Normal")]}),
    ("support_threshold_angle", "process", "Supports", "Overhang angle for supports", "int",
     {"min": 0, "max": 90, "unit": "°"}),
    ("support_top_z_distance", "process", "Supports", "Gap above supports", "float",
     {"min": 0, "max": 2, "unit": "mm"}),
    # Adhesion
    ("brim_width", "process", "Adhesion", "Brim width", "float", {"min": 0, "max": 50, "unit": "mm"}),
    ("skirt_loops", "process", "Adhesion", "Skirt loops", "int", {"min": 0, "max": 20}),
    ("elefant_foot_compensation", "process", "Adhesion", "Elephant foot compensation", "float",
     {"min": 0, "max": 2, "unit": "mm"}),
    # Speed
    ("outer_wall_speed", "process", "Speed", "Outer wall speed", "int", {"min": 1, "max": 1000, "unit": "mm/s"}),
    ("inner_wall_speed", "process", "Speed", "Inner wall speed", "int", {"min": 1, "max": 1000, "unit": "mm/s"}),
    ("sparse_infill_speed", "process", "Speed", "Infill speed", "int", {"min": 1, "max": 1000, "unit": "mm/s"}),
    ("initial_layer_speed", "process", "Speed", "First layer speed", "int", {"min": 1, "max": 500, "unit": "mm/s"}),
    ("travel_speed", "process", "Speed", "Travel speed", "int", {"min": 1, "max": 2000, "unit": "mm/s"}),
    # Temperature and cooling (the filament preset)
    ("nozzle_temperature", "filament", "Temperature and cooling", "Nozzle temperature", "int",
     {"min": 150, "max": 450, "unit": "°C"}),
    ("nozzle_temperature_initial_layer", "filament", "Temperature and cooling", "Nozzle temperature, first layer",
     "int", {"min": 150, "max": 450, "unit": "°C"}),
    ("bed_temperature", "filament", "Temperature and cooling", "Bed temperature", "int",
     {"min": 0, "max": 150, "unit": "°C"}),
    ("fan_max_speed", "filament", "Temperature and cooling", "Fan speed, highest", "int",
     {"min": 0, "max": 100, "unit": "%"}),
    ("fan_min_speed", "filament", "Temperature and cooling", "Fan speed, lowest", "int",
     {"min": 0, "max": 100, "unit": "%"}),
    ("filament_flow_ratio", "filament", "Temperature and cooling", "Flow ratio", "float", {"min": 0.5, "max": 1.5}),
    ("filament_max_volumetric_speed", "filament", "Temperature and cooling", "Max flow", "float",
     {"min": 0.5, "max": 100, "unit": "mm³/s"}),
    # Retraction (the printer preset)
    ("retraction_length", "machine", "Retraction", "Retraction length", "float", {"min": 0, "max": 20, "unit": "mm"}),
    ("retraction_speed", "machine", "Retraction", "Retraction speed", "int", {"min": 1, "max": 200, "unit": "mm/s"}),
    ("z_hop", "machine", "Retraction", "Z hop", "float", {"min": 0, "max": 5, "unit": "mm"}),
    # Special
    ("spiral_mode", "process", "Special", "Vase mode", "bool", {}),
    ("print_sequence", "process", "Special", "Print order", "choice",
     {"choices": [("by layer", "Layer by layer"), ("by object", "One object at a time")]}),
    ("enable_prime_tower", "process", "Special", "Prime tower", "bool", {}),
    ("enable_arc_fitting", "process", "Special", "Arc fitting", "bool", {}),
]
SETTINGS = [{"key": k, "section": s, "group": g, "label": lab, "kind": kind, **d} for k, s, g, lab, kind, d in _S]
BY_KEY = {s["key"]: s for s in SETTINGS}
# One dialog field that sets the bed temperature for every plate type OrcaSlicer knows.
BED_KEYS = ("hot_plate_temp", "cool_plate_temp", "eng_plate_temp", "textured_plate_temp", "supertack_plate_temp")
# Where other keys (typed by their OrcaSlicer name) go, by how OrcaSlicer names them.
FILAMENT_HINT = re.compile(r"^(filament_|nozzle_temperature|.*_plate_temp|fan_|overhang_fan|slow_down|"
                           r"close_fan|reduce_fan|additional_cooling|temperature_vitrification|chamber_temperature)")
MACHINE_HINT = re.compile(r"^(retract|retraction_|z_hop|deretraction|wipe|machine_|nozzle_diameter|printable_)")


def section_of(key: str) -> str:
    if key in BY_KEY:
        return BY_KEY[key]["section"]
    if FILAMENT_HINT.match(key):
        return "filament"
    if MACHINE_HINT.match(key):
        return "machine"
    return "process"


def spec() -> dict:
    return {"settings": SETTINGS, "groups": list(dict.fromkeys(s["group"] for s in SETTINGS))}


def _number(s: dict, raw: str):
    try:
        v = float(raw.replace(",", "."))
    except ValueError:
        raise ValueError(tr("{label}: write a number", label=tr(s["label"]))) from None
    if s["kind"] == "int":
        if v != int(v):
            raise ValueError(tr("{label}: write a whole number", label=tr(s["label"])))
        v = int(v)
    lo, hi = s.get("min"), s.get("max")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(tr("{label}: between {min} and {max}", label=tr(s["label"]), min=lo, max=hi))
    return v


def clean_extra(extra: dict | None) -> dict[str, str]:
    """Check the owner's settings; returns {key: value as text}. Raises ValueError with a reason to show."""
    out: dict[str, str] = {}
    for key, raw in (extra or {}).items():
        key = str(key).strip()
        if raw is None or str(raw).strip() == "":
            continue
        raw = str(raw).strip()
        if not KEY.match(key):
            raise ValueError(tr("“{key}” isn't an OrcaSlicer setting name", key=key[:40]))
        if len(raw) > MAX_VALUE or "\n" in raw or "\r" in raw:
            raise ValueError(tr("The value of {key} is too long", key=key))
        s = BY_KEY.get(key)
        if s and s["kind"] in ("int", "float"):
            v = _number(s, raw)
            raw = str(v)
        elif s and s["kind"] == "bool":
            if raw.lower() not in ("0", "1", "true", "false"):
                raise ValueError(tr("{label}: on or off", label=tr(s["label"])))
            raw = "1" if raw.lower() in ("1", "true") else "0"
        elif s and s["kind"] == "choice" and raw not in {c[0] for c in s["choices"]}:
            raise ValueError(tr("{label}: choose one of the options", label=tr(s["label"])))
        out[key] = raw
    if len(out) > 200:
        raise ValueError(tr("Too many settings"))
    return out


def overrides(supports: str = "off", infill: int | None = None, walls: int | None = None,
              brim: str = "auto", extra: dict | None = None) -> dict:
    """The changes to OrcaSlicer's presets for one slice: {"process": {...}, "filament": {...}, "machine": {...}}.
    The simple choices win over the same keys in ``extra``."""
    ov: dict[str, dict] = {"process": {}, "filament": {}, "machine": {}}
    for key, val in (extra or {}).items():
        if key == "bed_temperature":
            for k in BED_KEYS:
                ov["filament"][k] = [val]
                ov["filament"][f"{k}_initial_layer"] = [val]
            continue
        sec = section_of(key)
        ov[sec][key] = val if sec == "process" else [val]
    proc = ov["process"]
    if supports == "off":
        proc["enable_support"] = "0"
    else:
        proc["enable_support"] = "1"
        proc.setdefault("support_type", "tree(auto)")
        proc["support_on_build_plate_only"] = "1" if supports == "auto" else "0"
    if infill is not None:
        proc["sparse_infill_density"] = f"{max(0, min(int(infill), 100))}%"
    if walls is not None:
        proc["wall_loops"] = str(max(1, min(int(walls), 20)))
    if brim == "on":
        proc["brim_type"] = "outer_only"
        proc.setdefault("brim_width", "5")
    elif brim == "off":
        proc["brim_type"] = "no_brim"
    return {k: v for k, v in ov.items() if v}


def summary(supports: str, infill, walls, brim: str, extra: dict | None) -> str:
    """A short line for the sliced file: what the owner changed."""
    bits = []
    if supports != "off":
        bits.append(tr("supports"))
    if infill is not None:
        bits.append(f"{infill}% {tr('infill')}")
    if walls is not None:
        bits.append(tr("{n} walls", n=walls))
    if brim == "on":
        bits.append(tr("brim"))
    if extra:
        bits.append(tr("{n} more", n=len(extra)))
    return ", ".join(bits)


# ------------------------------------------------------------ saved setting sets
class Profiles:
    """The owner's saved setting sets, kept in setting ``slicer.profiles`` (a list)."""
    FIELDS = ("supports", "infill", "walls", "brim", "extra")

    def __init__(self, settings):
        self.settings = settings

    def all(self) -> list[dict]:
        return list(self.settings.get("slicer.profiles", []) or [])

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.all() if p["id"] == pid), None)

    def _check(self, data: dict) -> dict:
        name = (data.get("name") or "").strip()[:60]
        if not name:
            raise ValueError(tr("Give the settings a name"))
        supports = data.get("supports") or "off"
        brim = data.get("brim") or "auto"
        infill, walls = data.get("infill"), data.get("walls")
        if supports not in SUPPORTS or brim not in BRIMS:
            raise ValueError(tr("Unknown choice"))
        if infill is not None and not (0 <= int(infill) <= 100):
            raise ValueError(tr("Infill must be 0 to 100 %"))
        if walls is not None and not (1 <= int(walls) <= 20):
            raise ValueError(tr("Walls must be 1 to 20"))
        return {"name": name, "supports": supports, "infill": None if infill is None else int(infill),
                "walls": None if walls is None else int(walls), "brim": brim, "extra": clean_extra(data.get("extra"))}

    def save(self, data: dict, pid: str | None = None) -> dict:
        clean = self._check(data)
        allp = self.all()
        if pid and not any(p["id"] == pid for p in allp):
            raise KeyError(pid)
        if any(p["name"].lower() == clean["name"].lower() and p["id"] != pid for p in allp):
            raise ValueError(tr("You already have settings called {name}", name=clean["name"]))
        if pid:
            p = next((p for p in allp if p["id"] == pid), None)
            if not p:
                raise KeyError(pid)
            p.update(clean)
        else:
            if len(allp) >= MAX_PROFILES:
                raise ValueError(tr("Too many saved settings. Delete some first."))
            p = {"id": secrets.token_hex(4), **clean}
            allp.append(p)
        allp.sort(key=lambda x: x["name"].lower())
        self.settings.set("slicer.profiles", allp)
        return p

    def delete(self, pid: str) -> bool:
        allp = self.all()
        rest = [p for p in allp if p["id"] != pid]
        if len(rest) == len(allp):
            return False
        self.settings.set("slicer.profiles", rest)
        return True
