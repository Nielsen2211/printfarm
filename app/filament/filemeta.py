"""Read filament use and print time from sliced files (G-code or sliced 3MF).

Supports what Bambu Studio, OrcaSlicer, PrusaSlicer, SuperSlicer and Cura write. Everything
is best effort: a file without the information gives an empty result, never an error.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from . import materials

HEAD = 256 * 1024
TAIL = 512 * 1024

_DUR = re.compile(r"(?:(\d+)\s*d)?\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?!m))?\s*(?:(\d+)\s*s)?", re.I)


def parse_duration(text: str) -> int | None:
    text = text.strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return int(float(text))
    m = _DUR.fullmatch(text)
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def _floats(text: str) -> list[float]:
    out = []
    for part in re.split(r"[,;]", text):
        try:
            out.append(float(part.strip()))
        except ValueError:
            pass
    return out


def parse_gcode_text(text: str) -> dict:
    """Pull metadata out of G-code comments. Returns keys: grams (list per filament),
    time_s, material, colors."""
    meta: dict = {}
    grams = lengths_mm = None
    for line in text.splitlines():
        if not line.startswith(";"):
            continue
        s = line.lstrip("; ").rstrip()
        low = s.lower()
        key, sep, val = s.partition("=")
        if not sep:
            key, sep, val = s.partition(":")
        key = key.strip().lower()
        val = val.strip()
        if not sep:
            continue
        if key in ("filament used [g]", "total filament weight [g]", "filament weight [g]"):
            g = _floats(val)
            if g and (grams is None or key == "filament used [g]"):
                grams = g
        elif key == "total filament used [g]" and grams is None:
            grams = _floats(val)
        elif key == "filament used [mm]" and lengths_mm is None:
            lengths_mm = _floats(val)
        elif key == "filament used" and val.endswith("m") and lengths_mm is None:  # Cura: 1.234m
            lengths_mm = [x * 1000 for x in _floats(val.replace("m", ""))]
        elif key == "time" and low.startswith("time:"):  # Cura ;TIME:1234
            meta.setdefault("time_s", parse_duration(val))
        elif key.startswith("estimated printing time") or key in ("total estimated time", "model printing time"):
            d = parse_duration(val)
            if d:
                meta.setdefault("time_s", d)
        elif key in ("filament_type", "material") and val:
            meta.setdefault("material", val.split(";")[0].split(",")[0].strip())
        elif key in ("filament_colour", "filament_color", "extruder_colour") and val and "colors" not in meta:
            cols = [c.strip() for c in re.split(r"[;,]", val) if c.strip().startswith("#")]
            if cols:
                meta["colors"] = cols
    if grams:
        meta["grams"] = [round(g, 2) for g in grams]
    elif lengths_mm:
        meta["grams"] = [round(materials.length_to_grams(x, meta.get("material")), 2) for x in lengths_mm]
    return meta


def _read_gcode_file(path: Path) -> str:
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(HEAD)
        tail = b""
        if size > HEAD:
            fh.seek(max(HEAD, size - TAIL))
            tail = fh.read()
    return (head + b"\n" + tail).decode("utf-8", "replace")


def parse_3mf(path: Path, plate: int | None = None) -> dict:
    meta: dict = {}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "Metadata/slice_info.config" in names:
            root = ElementTree.fromstring(z.read("Metadata/slice_info.config"))
            plates = root.findall("plate")
            chosen = None
            for p in plates:
                idx = next((m.get("value") for m in p.findall("metadata") if m.get("key") == "index"), None)
                if plate is None or str(plate) == idx:
                    chosen = p
                    break
            if chosen is not None:
                for m in chosen.findall("metadata"):
                    if m.get("key") == "prediction" and m.get("value"):
                        meta["time_s"] = int(float(m.get("value")))
                fils = chosen.findall("filament")
                if fils:
                    meta["grams"] = [round(float(f.get("used_g") or 0), 2) for f in fils]
                    meta["material"] = fils[0].get("type") or None
                    meta["colors"] = [f.get("color") for f in fils if f.get("color")]
                    meta["slots"] = [int(f.get("id") or i + 1) - 1 for i, f in enumerate(fils)]
        if "grams" not in meta:
            gcodes = sorted(n for n in names if n.endswith(".gcode"))
            if gcodes:
                with z.open(gcodes[0]) as fh:
                    meta = {**parse_gcode_text(fh.read(HEAD).decode("utf-8", "replace")), **meta}
    return {k: v for k, v in meta.items() if v not in (None, [], "")}


def parse_file(path: Path | str, options: dict | None = None) -> dict:
    path = Path(path)
    try:
        if path.suffix.lower() == ".3mf":
            return parse_3mf(path, (options or {}).get("plate"))
        if path.suffix.lower() in (".gcode", ".gco", ".g"):
            return parse_gcode_text(_read_gcode_file(path))
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, ValueError):
        pass
    return {}
