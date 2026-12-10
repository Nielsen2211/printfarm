"""The generators: what each one makes, what the owner can choose, and how the choices become OpenSCAD ``-D`` settings.

Every choice is checked here against its field (numbers in range, choices from the list, text short and without
control characters), and text is written as a quoted OpenSCAD string, so nothing typed in the browser becomes
OpenSCAD code. A new generator is one ``register(Generator(...))`` call: a .scad file in ``vendor/`` (with its
licence next to it), the fields, and ``build()`` that turns checked choices into defines.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..i18n import tr
from . import textfit

VENDOR = Path(__file__).parent / "vendor"
FONT = "Liberation Sans:style=Bold"      # comes with OpenSCAD itself
MAX_TEXT = 40


class ParamError(ValueError):
    """A choice that can't be made, as an English sentence for tr()."""

    def __init__(self, msg: str, **kw):
        super().__init__(msg)
        self.kw = kw


@dataclass
class Field:
    key: str
    kind: str                     # text | number | choice | bool
    label: str
    default: object = None
    lo: float | None = None
    hi: float | None = None
    step: float = 1
    unit: str = ""
    options: list = field(default_factory=list)     # [(value, label)]
    hint: str = ""
    show: dict | None = None      # {other key: [values]}: only shown (and used) then
    fill: str = ""                # filled from a spool: brand_material | material | color | temp | temp_range | ...

    def view(self) -> dict:
        """For the page, in the person's language."""
        d = {"key": self.key, "kind": self.kind, "label": tr(self.label), "default": self.default}
        for k in ("lo", "hi", "unit", "hint", "show", "fill"):
            v = getattr(self, k)
            if v not in (None, "", {}):
                d[k] = tr(v) if k in ("unit", "hint") else v
        if self.kind == "number":
            d["step"] = self.step
        if self.options:
            d["options"] = [[v, tr(label)] for v, label in self.options]
        return d

    def clean(self, raw):
        if raw is None:
            raw = self.default
        if self.kind == "text":
            if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
                raise ParamError("{what}: write some text.", what=self.label)
            s = re.sub(r"[\x00-\x1f\x7f]", "", str(raw)).strip()
            if len(s) > MAX_TEXT:
                raise ParamError("{what} can be at most {n} characters.", what=self.label, n=MAX_TEXT)
            return s
        if self.kind == "bool":
            if isinstance(raw, bool):
                return raw
            if raw in (0, 1):
                return bool(raw)
            raise ParamError("Use true or false.")
        if self.kind == "choice":
            if raw not in {o[0] for o in self.options}:
                raise ParamError("Unknown choice for {what}.", what=self.label)
            return raw
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise ParamError("{what} must be a number.", what=self.label)
        try:
            v = float(raw)
        except ValueError:
            raise ParamError("{what} must be a number.", what=self.label) from None
        if not math.isfinite(v) or (self.lo is not None and v < self.lo) or (self.hi is not None and v > self.hi):
            raise ParamError("{what} must be from {lo} to {hi}.", what=self.label, lo=_n(self.lo), hi=_n(self.hi))
        if self.step >= 1:
            v = round(v)
        return round(v, 3)


@dataclass
class Generator:
    id: str
    group: str                    # labels | filament | calibration
    title: str
    lead: str
    scad: str                     # relative to vendor/
    credit: dict                  # {"name", "by", "url", "license"}
    fields: list[Field]
    build: Callable[[dict], dict]               # checked choices -> {"defines": {...}, "name": str, "size": [mm]}
    tune: Callable[[dict], dict] | None = None  # checked choices -> G-code change per section (see tune.py)
    icon: str = "box"
    check: Callable[[dict], None] | None = None

    @property
    def path(self) -> Path:
        return VENDOR / self.scad

    def defaults(self) -> dict:
        return {f.key: f.default for f in self.fields}

    def clean(self, raw: dict | None) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        out = {f.key: f.clean(raw.get(f.key)) for f in self.fields}
        if self.check:
            self.check(out)
        return out

    def view(self) -> dict:
        return {"id": self.id, "group": self.group, "title": tr(self.title), "lead": tr(self.lead), "icon": self.icon,
                "credit": self.credit, "fields": [f.view() for f in self.fields], "defaults": self.defaults(),
                "tower": self.group == "calibration"}


REGISTRY: dict[str, Generator] = {}


def register(g: Generator) -> Generator:
    REGISTRY[g.id] = g
    return g


def get(gid: str) -> Generator | None:
    return REGISTRY.get(gid)


# ---------------------------------------------------------------- helpers
def _n(v) -> str:
    if v is None:
        return ""
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def q(s: str) -> str:
    """An OpenSCAD string literal."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def num(v: float) -> str:
    return _n(round(float(v), 4))


def b(v: bool) -> str:
    return "true" if v else "false"


def safe_name(*parts: str) -> str:
    s = " ".join(p for p in parts if p).strip()
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", s)
    s = re.sub(r"\s+", " ", s).strip()[:80]
    return s or "model"


# ---------------------------------------------------------------- labels
LABEL_USES = {
    # use: (width, height, thickness, holes, corner)
    "plate": (100, 30, 2.0, "screws", 3),
    "shelf": (60, 16, 1.2, "none", 1.5),
    "gridfinity": (36, 11, 1.0, "none", 1),
    "spool": (70, 24, 1.4, "none", 3),
}


ASC, DESC = 1.0, 0.24       # room above and below the baseline per unit of text size (accents, descenders)


def label_layout(p: dict, lines: list[str]) -> dict:
    """Text sizes and baselines that fit the plate; holes keep their room free."""
    w, h = p["width"], p["height"]
    rim = p.get("rim_mm", 0) or 0
    margin = max(1.2, min(w, h) * 0.08) + rim
    side = margin + (p["hole_d"] + 2.5 if p["holes"] == "screws" else 0) + (1.0 if p.get("align") == "left" else 0)
    top = (p["hole_d"] + 2.0) if p["holes"] == "hang" else 0
    free_w, free_h = w - 2 * side, h - 2 * margin - top
    lines = [l for l in lines if l]
    if not lines:
        return {"side": side, "top": top, "sizes": [], "ys": [], "lines": []}
    # line 1 gets the most room, the others 70 % of it; a little space between lines
    weights = [1.0] + [0.7] * (len(lines) - 1)
    gap = 0.12
    unit = free_h / (sum(weights) * (ASC + DESC) + gap * (len(lines) - 1))
    sizes = [textfit.fit(line, unit * wt, free_w * 0.97, min_size=1.2) for line, wt in zip(lines, weights)]
    boxes = [(s * ASC, s * DESC) for s in sizes]
    block = sum(a + d for a, d in boxes) + gap * unit * (len(lines) - 1)
    y = -top / 2 + block / 2
    ys = []
    for a, d in boxes:
        ys.append(round(y - a, 3))
        y -= a + d + gap * unit
    return {"side": side, "top": top, "sizes": sizes, "ys": ys, "lines": lines}


def label_defines(p: dict, lines: list[str]) -> dict:
    lay = label_layout(p, lines)
    d = {"width": num(p["width"]), "height": num(p["height"]), "thickness": num(p["thickness"]),
         "corner": num(min(p.get("corner", 2), p["height"] / 2)), "style": q(p["style"]), "text_depth": num(p["depth"]),
         "rim": num(p.get("rim_mm", 0) or 0), "holes": q(p["holes"]), "hole_d": num(p["hole_d"]),
         "align": q(p.get("align", "center")), "side_room": num(lay["side"]), "top_room": num(lay["top"]),
         "font": q(FONT)}
    for i in range(3):
        k = i + 1
        if i < len(lay["lines"]):
            d[f"line{k}"] = q(lay["lines"][i])
            d[f"size{k}"] = num(lay["sizes"][i])
            d[f"y{k}"] = num(lay["ys"][i])
        else:
            d[f"line{k}"] = q("")
    return d


LABEL_FIELDS = [
    Field("use", "choice", "Made for", "plate", options=[
        ("plate", "Name plate (door, machine, box)"), ("shelf", "Shelf edge"),
        ("gridfinity", "Gridfinity bin tab"), ("free", "My own size")]),
    Field("line1", "text", "Text", "Workshop"),
    Field("line2", "text", "Second line", ""),
    Field("line3", "text", "Third line", "", show={"use": ["plate", "shelf", "free"]}),
    Field("units", "number", "Bin width", 1, 1, 8, unit="units of 42 mm", show={"use": ["gridfinity"]},
          hint="The label fits the tab of a Gridfinity Rebuilt bin."),
    Field("width", "number", "Width", 100, 15, 250, unit="mm", show={"use": ["free"]}),
    Field("height", "number", "Height", 30, 8, 120, unit="mm", show={"use": ["free"]}),
    Field("style", "choice", "Letters", "raised", options=[("raised", "Raised"), ("cut", "Cut in")]),
    Field("holes", "choice", "Mounting", "auto", options=[
        ("auto", "As usual for this use"), ("none", "None (glue or tape)"), ("screws", "Screw holes at the sides"),
        ("hang", "Hole at the top"), ("magnet", "Magnet pocket in the back (6 × 2 mm)")],
          show={"use": ["plate", "shelf", "free"]}),
    Field("colors", "choice", "Colours", "one", options=[
        ("one", "One colour"), ("two", "Two colours: letters in another filament (AMS, multi-tool)"),
        ("change", "Two colours with one nozzle: pause to change filament under the letters")],
          hint="Two colours makes a 3MF with the plate and the letters as two parts."),
    Field("rim", "bool", "Raised edge", False),
    Field("align", "choice", "Text alignment", "center", options=[("center", "Centred"), ("left", "Left")]),
]


def _label_params(p: dict) -> dict:
    use = p["use"]
    if use == "free":
        w, h = p["width"], p["height"]
        t, holes, corner = 2.0, "none", 2
    elif use == "gridfinity":
        w, h, t, holes, corner = LABEL_USES["gridfinity"]
        w = 42 * int(p["units"]) - 6
    else:
        w, h, t, holes, corner = LABEL_USES[use]
    if p.get("holes", "auto") != "auto" and use != "gridfinity":
        holes = p["holes"]
    if holes == "magnet":
        t = max(t, 3.0)
    return {"width": w, "height": h, "thickness": t, "corner": corner, "holes": holes, "hole_d": 3.4,
            "style": p["style"], "depth": 0.6, "rim_mm": 1.0 if p["rim"] else 0, "align": p["align"]}


def _colours(p: dict, thickness: float, out: dict) -> dict:
    """Two colours: the plate and the letters as two parts, or a pause where the letters start."""
    if p["colors"] == "two":
        out["two"] = True
        out["name"] = out["name"][:-4] + ".3mf"
    elif p["colors"] == "change":
        if p["style"] != "raised":
            raise ParamError("A filament change with one nozzle needs raised letters.")
    return out


def label_tune(p: dict) -> dict | None:
    """The pause for a filament change on top of the plate, when asked for."""
    if p.get("colors") != "change":
        return None
    t = _label_params(p)["thickness"] if "use" in p else 1.4
    return {"kind": "pause", "base": t, "section": 1, "values": [0]}


def _label_build(p: dict) -> dict:
    q_ = _label_params(p)
    lines = [p["line1"], p["line2"]] + ([p["line3"]] if p["use"] != "gridfinity" else [])
    if not any(lines):
        raise ParamError("Write the text for the label.")
    if q_["holes"] == "screws" and q_["width"] < 40:
        raise ParamError("Screw holes need a label at least 40 mm wide.")
    return _colours(p, q_["thickness"], {
        "defines": label_defines(q_, lines), "name": safe_name(tr("Label"), p["line1"] or p["line2"]) + ".stl",
        "size": [q_["width"], q_["height"], round(q_["thickness"] + (0.6 if p["style"] == "raised" or p["rim"] else 0), 1)]})


register(Generator(
    id="label", group="labels", title="Label", icon="tag",
    lead="Name plates, shelf labels and labels for Gridfinity bins, with raised or cut-in text.",
    scad="spoolmill/label.scad",
    credit={"name": "Spoolmill label", "by": "Spoolmill", "url": "", "license": "AGPL-3.0"},
    fields=LABEL_FIELDS, build=_label_build, tune=label_tune))


# ---------------------------------------------------------------- spool label
SPOOL_FIELDS = [
    Field("line1", "text", "Brand and material", "", fill="brand_material"),
    Field("line2", "text", "Colour", "", fill="color"),
    Field("line3", "text", "Temperatures", "", fill="temps"),
    Field("size", "choice", "Size", "70x24", options=[
        ("70x24", "70 × 24 mm (side of the spool)"), ("50x20", "50 × 20 mm (small spools)"),
        ("90x30", "90 × 30 mm (big spools, boxes)")]),
    Field("style", "choice", "Letters", "raised", options=[("raised", "Raised"), ("cut", "Cut in")]),
    Field("colors", "choice", "Colours", "one", options=[
        ("one", "One colour"), ("two", "Two colours: letters in another filament (AMS, multi-tool)"),
        ("change", "Two colours with one nozzle: pause to change filament under the letters")],
          hint="Two colours makes a 3MF with the plate and the letters as two parts."),
    Field("rim", "bool", "Raised edge", True),
]


def _spool_build(p: dict) -> dict:
    w, h = (int(x) for x in p["size"].split("x"))
    lines = [p["line1"], p["line2"], p["line3"]]
    if not any(lines):
        raise ParamError("Pick a spool or write the text for the label.")
    q_ = {"width": w, "height": h, "thickness": 1.4, "corner": 3, "holes": "none", "hole_d": 3.4,
          "style": p["style"], "depth": 0.6, "rim_mm": 1.0 if p["rim"] else 0, "align": "center"}
    return _colours(p, 1.4, {
        "defines": label_defines(q_, lines), "name": safe_name(tr("Spool label"), p["line1"], p["line2"]) + ".stl",
        "size": [w, h, 2.0 if p["style"] == "raised" or p["rim"] else 1.4]})


register(Generator(
    id="spool-label", group="filament", title="Spool label", icon="spool",
    lead="A label for the side of a spool with brand, material, colour and temperatures from your stock.",
    scad="spoolmill/label.scad",
    credit={"name": "Spoolmill label", "by": "Spoolmill", "url": "", "license": "AGPL-3.0"},
    fields=SPOOL_FIELDS, build=_spool_build, tune=label_tune))


# ---------------------------------------------------------------- filament swatch
SWATCH_W, SWATCH_H, SWATCH_T = 79.5, 30, 2.2
SWATCH_FIELDS = [
    Field("upper", "text", "Brand and material", "Spoolmill PLA", fill="brand_material"),
    Field("left", "text", "Bottom left", "215°C", fill="temp", hint="Often the temperature you print it at."),
    Field("right", "text", "Bottom right", "Grey", fill="color"),
    Field("edge", "text", "On the top edge", "PLA", fill="material", hint="Short, so you find it in a box."),
    Field("text_type", "choice", "Letters", "embossed", options=[("embossed", "Cut in"), ("raised", "Raised")]),
    Field("tests", "bool", "Test shapes on the edges (holes, overhang, bridge)", True),
    Field("hang", "choice", "Pin hole", "none", options=[("none", "None"), ("top", "At the top"),
                                                       ("right", "At the right"), ("both", "Both")]),
]


def _spaced(s: str) -> str:
    s = re.sub(r"\s+", "", s or "").upper()[:10]
    return " ".join(s)


def _swatch_build(p: dict) -> dict:
    inner = SWATCH_W - 2 * 2.0                 # wall = 2
    # the top line shares its row with the hole and, with the tests, six test circles at the left
    room = SWATCH_W - 2.0 - (38.0 if p["tests"] else 9.0)
    upper = textfit.fit(p["upper"], 5, room, 2.0) if p["upper"] else 5
    lower_w = textfit.width(p["left"], 1) + textfit.width(p["right"], 1)
    lower = round(max(2.5, min(5, (inner - 4) / lower_w)), 2) if lower_w else 5
    d = {"textstring1": q(p["upper"]), "textstring2": q(p["left"]), "textstring3": q(p["right"]),
         "texttop_configurable": q(_spaced(p["edge"]) or " "), "fontname": q(FONT),
         "textsize_upper": num(upper), "textsize_lower": num(lower), "text_type": q(p["text_type"]),
         "edge_tests": q("enabled" if p["tests"] else "disabled"), "tack_hole": q(p["hang"])}
    return {"defines": d, "name": safe_name(tr("Swatch"), p["upper"], p["right"]) + ".stl",
            "size": [SWATCH_W, SWATCH_H, SWATCH_T]}


register(Generator(
    id="swatch", group="filament", title="Filament swatch", icon="layers",
    lead="A small sample card that shows colour, layer heights and how the filament bridges and overhangs.",
    scad="swatch/swatch.scad",
    credit={"name": "Customizable Filament Swatch", "by": "MC Geisler (Makkuro)",
            "url": "https://www.printables.com/model/27814-filament-swatch", "license": "CC BY 4.0"},
    fields=SWATCH_FIELDS, build=_swatch_build))


# ---------------------------------------------------------------- calibration towers (AutoTowersGenerator)
AUTOTOWERS = {"name": "AutoTowersGenerator", "by": "Brad Kartchner",
              "url": "https://github.com/kartchnb/AutoTowersPlugin", "license": "AGPL-3.0"}
MAX_SECTIONS = 15


def tower_values(start: float, end: float, step: float) -> list[float]:
    """The value of each section, as the tower .scad files count them."""
    step = abs(step)
    count = math.ceil(abs(end - start) / step + 1 - 1e-9)
    sign = 1 if end > start else -1
    return [round(start + sign * step * i, 3) for i in range(count)]


def _tower_check(p: dict):
    if p["step"] <= 0:
        raise ParamError("The step must be more than 0.")
    n = len(tower_values(p["start"], p["end"], p["step"]))
    if n < 2:
        raise ParamError("Pick a start and an end that differ.")
    if n > MAX_SECTIONS:
        raise ParamError("That makes {n} sections. Use a bigger step (at most {max} sections).", n=n, max=MAX_SECTIONS)


TEMP_BASE, TEMP_SECTION = 0.801, 8.001
FLOW_BASE, FLOW_SECTION = 0.841, 8.401


def _temp_build(p: dict) -> dict:
    vals = tower_values(p["start"], p["end"], p["step"])
    d = {"Tower_Label": q(p["label"]), "Column_Label": q(""), "Section_Label_Prefix": q(""),
         "Section_Label_Suffix": q(""), "Starting_Value": num(p["start"]), "Ending_Value": num(p["end"]),
         "Value_Change": num(p["step"]), "Base_Height": num(TEMP_BASE), "Section_Height": num(TEMP_SECTION),
         "Font": q(FONT)}
    w = TEMP_SECTION * 5.001 + 0.601 * 8
    return {"defines": d, "name": safe_name(tr("Temperature tower"), p["label"], f"{_n(vals[0])}-{_n(vals[-1])}") + ".stl",
            "size": [round(w, 1), round(TEMP_SECTION + 0.601 * 8, 1), round(TEMP_BASE + len(vals) * TEMP_SECTION, 1)]}


def _temp_tune(p: dict) -> dict:
    return {"kind": "temp", "base": TEMP_BASE, "section": TEMP_SECTION,
            "values": tower_values(p["start"], p["end"], p["step"])}


register(Generator(
    id="temp-tower", group="calibration", title="Temperature tower", icon="thermo",
    lead="Each section prints at its own nozzle temperature. Pick the one with the cleanest bridges and least stringing.",
    scad="autotowers/temptower.scad", credit=AUTOTOWERS,
    fields=[Field("start", "number", "Start (bottom)", 220, 150, 350, 5, "°C", fill="temp_hi"),
            Field("end", "number", "End (top)", 190, 150, 350, 5, "°C", fill="temp_lo"),
            Field("step", "number", "Step", 5, 1, 20, 1, "°C"),
            Field("label", "text", "Text on the side", "PLA", fill="material")],
    build=_temp_build, tune=_temp_tune, check=_tower_check))


def _retract_build(p: dict) -> dict:
    vals = tower_values(p["start"], p["end"], p["step"])
    d = {"Tower_Label": q(p["label"]), "Column_Label": q("mm"), "Section_Label_Prefix": q(""),
         "Section_Label_Suffix": q(""), "Starting_Value": num(p["start"]), "Ending_Value": num(p["end"]),
         "Value_Change": num(p["step"]), "Base_Height": num(TEMP_BASE), "Section_Height": num(TEMP_SECTION),
         "Font": q(FONT)}
    w = TEMP_SECTION * 5.001 + 0.601 * 8
    return {"defines": d, "name": safe_name(tr("Retraction tower"), p["label"], f"{_n(vals[0])}-{_n(vals[-1])} mm") + ".stl",
            "size": [round(w, 1), round(TEMP_SECTION + 0.601 * 8, 1), round(TEMP_BASE + len(vals) * TEMP_SECTION, 1)]}


def _retract_tune(p: dict) -> dict:
    return {"kind": "retract", "base": TEMP_BASE, "section": TEMP_SECTION,
            "values": tower_values(p["start"], p["end"], p["step"])}


register(Generator(
    id="retract-tower", group="calibration", title="Retraction test", icon="swap",
    lead="Each section pulls the filament back a different length between the two columns. Pick the one with the least strings.",
    scad="autotowers/retracttower.scad", credit=AUTOTOWERS,
    fields=[Field("start", "number", "Start (bottom)", 0.4, 0, 10, 0.1, "mm"),
            Field("end", "number", "End (top)", 2.0, 0, 10, 0.1, "mm",
                  hint="Direct drive: about 0.2 to 2 mm. Bowden: about 2 to 7 mm."),
            Field("step", "number", "Step", 0.2, 0.1, 2, 0.1, "mm"),
            Field("label", "text", "Text on the side", "PLA", fill="material")],
    build=_retract_build, tune=_retract_tune, check=_tower_check))


def _flow_build(p: dict) -> dict:
    vals = tower_values(p["start"], p["end"], p["step"])
    d = {"Tower_Label": q(p["label"]), "Tower_Secondary_Label": q("%"), "Section_Label_Prefix": q(""),
         "Section_Label_Suffix": q(""), "Starting_Value": num(p["start"]), "Ending_Value": num(p["end"]),
         "Value_Change": num(p["step"]), "Base_Height": num(FLOW_BASE), "Section_Size": num(FLOW_SECTION),
         "Section_Hole_Diameter": num(FLOW_SECTION / 2), "Font": q(FONT)}
    side = FLOW_SECTION * 2 + 0.601 * 8
    return {"defines": d, "name": safe_name(tr("Flow tower"), p["label"], f"{_n(vals[0])}-{_n(vals[-1])} %") + ".stl",
            "size": [round(side, 1), round(side, 1), round(FLOW_BASE + len(vals) * FLOW_SECTION, 1)]}


def _flow_tune(p: dict) -> dict:
    return {"kind": "flow", "base": FLOW_BASE, "section": FLOW_SECTION,
            "values": tower_values(p["start"], p["end"], p["step"])}


register(Generator(
    id="flow-tower", group="calibration", title="Flow tower", icon="chart",
    lead="Each section pushes a different amount of filament. Pick the one with closed top surfaces and no blobs.",
    scad="autotowers/flowtower.scad", credit=AUTOTOWERS,
    fields=[Field("start", "number", "Start (bottom)", 110, 50, 150, 1, "%"),
            Field("end", "number", "End (top)", 90, 50, 150, 1, "%"),
            Field("step", "number", "Step", 5, 1, 20, 1, "%"),
            Field("label", "text", "Text on the side", "PLA", fill="material")],
    build=_flow_build, tune=_flow_tune, check=_tower_check))
