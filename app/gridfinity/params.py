"""What the owner can choose, and how it becomes OpenSCAD ``-D`` settings for Gridfinity Rebuilt.

Only numbers and true/false ever reach OpenSCAD: every choice is checked here, so nothing typed in the browser
becomes OpenSCAD code. The variable names are the customizer variables at the top of
``vendor/gridfinity-rebuilt/gridfinity-rebuilt-bins.scad`` and ``...-baseplate.scad``.
"""
from __future__ import annotations

from pathlib import Path

VENDOR = Path(__file__).parent / "vendor" / "gridfinity-rebuilt"
GRID_MM = 42          # one Gridfinity unit, x and y
UNIT_MM = 7           # one height unit
LIP_MM = 4.4          # the stacking lip on top of a bin (nominal)
MAX_GRID = 10
MAX_UNITS = 20
MAX_DIV = 10

TABS = {"auto": 1, "full": 0, "left": 2, "center": 3, "right": 4, "none": 5}
# holes in the bottom of a bin: (refined_holes, magnet_holes, screw_holes)
HOLES = {"none": (False, False, False), "magnets": (False, True, False),
         "magnets_screws": (False, True, True), "refined": (True, False, False)}
PLATES = {"thin": 0, "weighted": 1, "skeleton": 2, "screw": 3, "screw_minimal": 4}

BIN_DEFAULTS = {"width": 2, "depth": 1, "height": 6, "div_x": 1, "div_y": 1, "tab": "auto", "scoop": True,
                "lip": True, "holes": "none", "only_corners": False}
PLATE_DEFAULTS = {"width": 3, "depth": 3, "fit": False, "drawer_w": 0, "drawer_d": 0, "style": "thin",
                  "magnets": False}


class ParamError(ValueError):
    """A choice that can't be made, as an English sentence for tr()."""

    def __init__(self, msg: str, **kw):
        super().__init__(msg)
        self.kw = kw


def _int(v, lo: int, hi: int, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ParamError("{what} must be a whole number.", what=what)
    try:
        f = float(v)
    except ValueError:
        raise ParamError("{what} must be a whole number.", what=what) from None
    if not f.is_integer():
        raise ParamError("{what} must be a whole number.", what=what)
    n = int(f)
    if not lo <= n <= hi:
        raise ParamError("{what} must be from {lo} to {hi}.", what=what, lo=lo, hi=hi)
    return n


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if v in (0, 1):
        return bool(v)
    raise ParamError("Use true or false.")


def _pick(v, options: dict, what: str):
    if v not in options:
        raise ParamError("Unknown choice for {what}.", what=what)
    return v


def clean(kind: str, raw: dict) -> dict:
    """The owner's choices, checked and with defaults filled in."""
    raw = dict(raw or {})
    if kind == "bin":
        p = {**BIN_DEFAULTS, **{k: v for k, v in raw.items() if k in BIN_DEFAULTS}}
        return {
            "width": _int(p["width"], 1, MAX_GRID, "Width"),
            "depth": _int(p["depth"], 1, MAX_GRID, "Depth"),
            "height": _int(p["height"], 2, MAX_UNITS, "Height"),
            "div_x": _int(p["div_x"], 0, MAX_DIV, "Rooms across"),
            "div_y": _int(p["div_y"], 0, MAX_DIV, "Rooms front to back"),
            "tab": _pick(p["tab"], TABS, "label tab"),
            "scoop": _bool(p["scoop"]),
            "lip": _bool(p["lip"]),
            "holes": _pick(p["holes"], HOLES, "holes"),
            "only_corners": _bool(p["only_corners"]),
        }
    if kind == "baseplate":
        p = {**PLATE_DEFAULTS, **{k: v for k, v in raw.items() if k in PLATE_DEFAULTS}}
        fit = _bool(p["fit"])
        out = {"fit": fit, "style": _pick(p["style"], PLATES, "style"), "magnets": _bool(p["magnets"])}
        if fit:
            out["drawer_w"] = _int(p["drawer_w"], GRID_MM, GRID_MM * MAX_GRID, "Drawer width")
            out["drawer_d"] = _int(p["drawer_d"], GRID_MM, GRID_MM * MAX_GRID, "Drawer depth")
            out["width"], out["depth"] = out["drawer_w"] // GRID_MM, out["drawer_d"] // GRID_MM
        else:
            out["width"] = _int(p["width"], 1, MAX_GRID, "Width")
            out["depth"] = _int(p["depth"], 1, MAX_GRID, "Depth")
        return out
    raise ParamError("Unknown kind of Gridfinity part.")


def _num(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    raise TypeError(v)


def defines(kind: str, p: dict) -> dict[str, str]:
    """OpenSCAD variables for checked choices (``clean()`` first)."""
    if kind == "bin":
        refined, magnet, screw = HOLES[p["holes"]]
        d = {"gridx": p["width"], "gridy": p["depth"], "gridz": p["height"], "gridz_define": 0,
             "divx": p["div_x"], "divy": p["div_y"], "style_tab": TABS[p["tab"]], "scoop": 1 if p["scoop"] else 0,
             "include_lip": p["lip"], "refined_holes": refined, "magnet_holes": magnet, "screw_holes": screw,
             "only_corners": p["only_corners"]}
    else:
        d = {"style_plate": PLATES[p["style"]], "enable_magnet": p["magnets"]}
        if p["fit"]:
            d.update(gridx=0, gridy=0, distancex=p["drawer_w"], distancey=p["drawer_d"])
        else:
            d.update(gridx=p["width"], gridy=p["depth"], distancex=0, distancey=0)
    return {k: _num(v) for k, v in d.items()}


def scad_file(kind: str) -> Path:
    return VENDOR / ("gridfinity-rebuilt-bins.scad" if kind == "bin" else "gridfinity-rebuilt-baseplate.scad")


def size_mm(kind: str, p: dict) -> list[float]:
    """Outer size in mm (x, y, z), as the owner thinks of it: the nominal grid, the lip included."""
    if kind == "bin":
        z = p["height"] * UNIT_MM + (LIP_MM if p["lip"] else 0)
        return [p["width"] * GRID_MM, p["depth"] * GRID_MM, round(z, 1)]
    if p["fit"]:
        return [p["drawer_w"], p["drawer_d"], 0]
    return [p["width"] * GRID_MM, p["depth"] * GRID_MM, 0]


def file_name(kind: str, p: dict) -> str:
    """A name that says what it is, so the library and the queue read well."""
    if kind == "bin":
        name = f"Gridfinity bin {p['width']}x{p['depth']}x{p['height']}"
        if p["div_x"] * p["div_y"] > 1:
            name += f" {p['div_x']}x{p['div_y']} rooms"
        elif p["div_x"] == 0 or p["div_y"] == 0:
            name += " solid"
        if p["holes"] != "none":
            name += f" {p['holes'].replace('_', '+')}"
        return name + ".stl"
    if p["fit"]:
        name = f"Gridfinity baseplate {p['drawer_w']}x{p['drawer_d']}mm"
    else:
        name = f"Gridfinity baseplate {p['width']}x{p['depth']}"
    if p["style"] != "thin":
        name += f" {p['style'].replace('_', ' ')}"
    if p["magnets"]:
        name += " magnets"
    return name + ".stl"
