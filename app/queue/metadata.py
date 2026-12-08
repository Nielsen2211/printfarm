"""Read slicer metadata (time, filament, printer, thumbnails) from G-code and 3MF files.

Supports Bambu Studio, OrcaSlicer, PrusaSlicer/SuperSlicer and Cura. Everything here is pure
(no database, no I/O except reading the given file) so it is easy to unit test.
"""
from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from xml.etree import ElementTree
from ..i18n import tr

HEAD_BYTES = 1_500_000   # slicer headers and thumbnails live at the top ...
TAIL_BYTES = 600_000     # ... and PrusaSlicer/Orca put the config block at the end
MAX_THUMB = 2_000_000

# Bambu printer_model_id codes seen in slice_info.config (fallback when project_settings is missing).
BAMBU_MODEL_IDS = {
    "BL-P001": "X1 Carbon", "BL-P002": "X1", "C13": "X1E", "C11": "P1P", "C12": "P1S",
    "N1": "A1 mini", "N2S": "A1", "O1D": "H2D",
}

PLA_DENSITY = 1.24  # g/cm³, used when a slicer only gives filament length


@dataclass
class Filament:
    type: str = ""
    color: str = ""         # "#RRGGBB" or ""
    grams: float | None = None
    slot: int | None = None  # filament index in the project (Bambu: 1-based id)


@dataclass
class Plate:
    index: int = 1
    est_time_s: int | None = None
    filament_g: float | None = None
    filaments: list[Filament] = field(default_factory=list)
    thumbnail: bytes | None = None   # PNG/JPG bytes; not serialised


@dataclass
class FileMeta:
    sliced: bool = False
    slicer: str = ""
    printer_model: str = ""
    nozzle: float | None = None
    layer_height: float | None = None
    plates: list[Plate] = field(default_factory=list)
    thumbnail: bytes | None = None   # picture of an unsliced project; not serialised
    model: dict | None = None        # 3D model (.stl/.obj/.step): {"size_mm": [x, y, z], "triangles": n}
    has_model: bool = False          # a .3mf with the 3D model in it: it can be sliced again for another printer

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("thumbnail", None)
        for p in d["plates"]:
            p.pop("thumbnail", None)
        return d


# ---------------------------------------------------------------- helpers
_DUR = re.compile(r"(\d+(?:\.\d+)?)\s*([dhms])", re.I)


def parse_duration(text: str) -> int | None:
    """'1d 2h 3m 4s' -> seconds. Plain numbers are seconds."""
    text = text.strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return int(float(text))
    total, found = 0.0, False
    for num, unit in _DUR.findall(text):
        found = True
        total += float(num) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit.lower()]
    return int(total) if found else None


def _num(v) -> float | None:
    try:
        return float(str(v).split(",")[0].split(";")[0].strip())
    except (TypeError, ValueError):
        return None


def _color(c: str) -> str:
    c = (c or "").strip().strip('"')
    if re.fullmatch(r"#?[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", c):
        return "#" + c.lstrip("#")[:6].upper()
    return ""


def _split(v: str) -> list[str]:
    return [x.strip().strip('"') for x in re.split(r"[;,]", v or "") if x.strip().strip('"')]


def clean_model(name: str) -> str:
    return re.sub(r"^(bambu lab|bambulab|prusa|original prusa|creality)\s+", "", (name or "").strip(), flags=re.I)


# ---------------------------------------------------------------- G-code
_KV = re.compile(r"^;\s*([^=:]+?)\s*(?:=|:)\s*(.*)$")
_THUMB_BEGIN = re.compile(r"^;\s*thumbnail(?:_(PNG|JPG|QOI))?\s+begin\s+(\d+)x(\d+)", re.I)


def _read_text(fh, size: int) -> str:
    if size <= HEAD_BYTES + TAIL_BYTES:
        return fh.read().decode("utf-8", "replace")
    head = fh.read(HEAD_BYTES)
    fh.seek(size - TAIL_BYTES)
    return (head + b"\n" + fh.read()).decode("utf-8", "replace")


def parse_gcode_text(text: str) -> tuple[FileMeta, Plate]:
    kv: dict[str, str] = {}
    thumbs: list[tuple[int, str, list[str]]] = []
    cur: list[str] | None = None
    first, heads = "", 0
    for line in text.splitlines():
        if not line.startswith(";"):
            continue
        if cur is not None:
            if re.match(r"^;\s*thumbnail(_\w+)?\s+end", line, re.I):
                cur = None
            else:
                cur.append(line[1:].strip())
            continue
        m = _THUMB_BEGIN.match(line)
        if m:
            fmt = (m.group(1) or "PNG").upper()
            cur = []
            if fmt != "QOI":
                thumbs.append((int(m.group(2)) * int(m.group(3)), fmt, cur))
            continue
        if heads < 12 and len(line) > 2:
            heads += 1
            first += " " + line[1:].strip()
        if line.startswith(";TIME:"):
            kv.setdefault("cura_time", line[6:])
            continue
        if line.startswith(";Filament used:"):
            kv.setdefault("cura_filament_m", line.split(":", 1)[1])
            continue
        if line.startswith(";TARGET_MACHINE.NAME:"):
            kv.setdefault("cura_machine", line.split(":", 1)[1])
            continue
        if line.startswith(";Layer height:"):
            kv.setdefault("layer_height", line.split(":", 1)[1])
            continue
        if "model printing time:" in line and "total estimated time:" in line:  # Bambu/Orca header
            kv.setdefault("total estimated time", line.split("total estimated time:", 1)[1])
            continue
        m = _KV.match(line)
        if m:
            kv.setdefault(m.group(1).strip().lower(), m.group(2).strip())

    meta = FileMeta(sliced=True)
    low = first.lower()
    meta.slicer = next((s for s in ("BambuStudio", "OrcaSlicer", "PrusaSlicer", "SuperSlicer", "Cura") if s.lower() in low.replace(" ", "")), "")
    if not meta.slicer and "cura_time" in kv:
        meta.slicer = "Cura"
    meta.printer_model = clean_model(kv.get("printer_model") or kv.get("cura_machine") or "")
    meta.nozzle = _num(kv.get("nozzle_diameter"))
    meta.layer_height = _num(kv.get("layer_height"))

    plate = Plate(index=1)
    for key in ("total estimated time", "estimated printing time (normal mode)", "estimated printing time"):
        if key in kv:
            plate.est_time_s = parse_duration(kv[key])
            break
    if plate.est_time_s is None and "cura_time" in kv:
        plate.est_time_s = parse_duration(kv["cura_time"])

    grams = None
    for key in ("total filament weight [g]", "total filament used [g]", "filament used [g]"):
        if key in kv:
            vals = [_num(x) for x in _split(kv[key])]
            vals = [v for v in vals if v is not None]
            if vals:
                grams = sum(vals) if key == "filament used [g]" else vals[0]
                break
    if grams is None and "cura_filament_m" in kv:
        metres = sum(v for v in (_num(x.rstrip("m")) for x in _split(kv["cura_filament_m"])) if v)
        grams = metres * 1000 * 3.14159 * 0.875 ** 2 / 1000 * PLA_DENSITY
    plate.filament_g = round(grams, 1) if grams is not None else None

    types = _split(kv.get("filament_type", ""))
    colors = [_color(c) for c in _split(kv.get("filament_colour", "") or kv.get("filament_color", ""))]
    per_g = [_num(x) for x in _split(kv.get("filament used [g]", ""))]
    n = max(len(types), 1 if grams else 0)
    for i in range(n):
        g = per_g[i] if i < len(per_g) else None
        if len(types) > 1 and g == 0:
            continue  # unused extruder/slot
        plate.filaments.append(Filament(type=types[i] if i < len(types) else "", color=colors[i] if i < len(colors) else "",
                                        grams=g if g is not None else (plate.filament_g if n == 1 else None), slot=i + 1))
    if thumbs:
        _, fmt, lines = max(thumbs, key=lambda x: x[0])
        try:
            data = base64.b64decode("".join(lines))
            if len(data) <= MAX_THUMB:
                plate.thumbnail = data
        except ValueError:
            pass
    meta.plates = [plate]
    return meta, plate


def parse_gcode(path: Path) -> FileMeta:
    size = path.stat().st_size
    with open(path, "rb") as fh:
        meta, _ = parse_gcode_text(_read_text(fh, size))
    return meta


# ---------------------------------------------------------------- 3MF
def parse_3mf(path: Path) -> FileMeta:
    meta = FileMeta()
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise ValueError(tr("The file isn't a valid 3MF file"))
    with z:
        names = set(z.namelist())

        def read(name, limit=5_000_000) -> bytes | None:
            if name not in names or z.getinfo(name).file_size > limit:
                return None
            return z.read(name)

        settings = {}
        raw = read("Metadata/project_settings.config")
        if raw:
            try:
                settings = json.loads(raw)
            except ValueError:
                settings = {}
        if settings:
            meta.printer_model = clean_model(str(settings.get("printer_model") or ""))
            meta.layer_height = _num(settings.get("layer_height"))
            nd = settings.get("nozzle_diameter")
            meta.nozzle = _num(nd[0] if isinstance(nd, list) and nd else nd)
            meta.slicer = "BambuStudio" if "BBL" in json.dumps(settings.get("inherits", "")) or meta.printer_model else ""

        plate_gcodes = sorted(int(m.group(1)) for n in names if (m := re.fullmatch(r"Metadata/plate_(\d+)\.gcode", n)))
        info = read("Metadata/slice_info.config")
        plates: dict[int, Plate] = {}
        if info:
            try:
                root = ElementTree.fromstring(info)
            except ElementTree.ParseError:
                root = None
            if root is not None:
                for pel in root.iter("plate"):
                    md = {m.get("key"): m.get("value") for m in pel.findall("metadata")}
                    idx = int(_num(md.get("index")) or len(plates) + 1)
                    p = Plate(index=idx)
                    pred = _num(md.get("prediction"))
                    p.est_time_s = int(pred) if pred else None
                    w = _num(md.get("weight"))
                    p.filament_g = round(w, 1) if w is not None else None
                    for f in pel.findall("filament"):
                        p.filaments.append(Filament(type=f.get("type") or "", color=_color(f.get("color") or ""),
                                                    grams=_num(f.get("used_g")), slot=int(_num(f.get("id")) or 0) or None))
                    if not meta.printer_model and md.get("printer_model_id") in BAMBU_MODEL_IDS:
                        meta.printer_model = BAMBU_MODEL_IDS[md["printer_model_id"]]
                    if meta.nozzle is None:
                        meta.nozzle = _num(md.get("nozzle_diameters"))
                    plates[idx] = p
        # Plates with G-code but no slice_info entry (e.g. OrcaSlicer variants): read the G-code header.
        for idx in plate_gcodes:
            if idx in plates and plates[idx].est_time_s is not None:
                continue
            with z.open(f"Metadata/plate_{idx}.gcode") as fh:
                head = fh.read(HEAD_BYTES).decode("utf-8", "replace")
            gm, gp = parse_gcode_text(head)
            gp.index = idx
            gp.thumbnail = None
            plates[idx] = gp
            meta.printer_model = meta.printer_model or gm.printer_model
        meta.sliced = bool(plate_gcodes)
        meta.has_model = zip_has_mesh(z)
        if not meta.sliced:
            plates = {}  # project file only: nothing printable without slicing
        for idx, p in plates.items():
            for cand in (f"Metadata/plate_{idx}.png", f"Metadata/plate_{idx}_small.png"):
                data = read(cand, MAX_THUMB)
                if data:
                    p.thumbnail = data
                    break
        meta.plates = [plates[i] for i in sorted(plates)]
        if not meta.plates:
            # keep a picture even for unsliced projects
            for cand in ("Metadata/plate_1.png", "Metadata/thumbnail.png", "Thumbnails/thumbnail.png"):
                data = read(cand, MAX_THUMB)
                if data:
                    meta.thumbnail = data
                    break
    return meta


def zip_has_mesh(z: zipfile.ZipFile) -> bool:
    """Does the 3MF hold real 3D geometry? A project saved in Bambu Studio or OrcaSlicer does (in 3D/3dmodel.model
    or 3D/Objects/*.model); a plate exported as .gcode.3mf has only the G-code and pictures."""
    for info in z.infolist():
        if not (info.filename.startswith("3D/") and info.filename.endswith(".model")):
            continue
        with z.open(info) as fh:
            tail = b""
            while chunk := fh.read(1 << 20):
                if b"<vertex" in tail + chunk:
                    return True
                tail = chunk[-16:]
    return False


def has_mesh(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return zip_has_mesh(z)
    except (OSError, zipfile.BadZipFile):
        return False


def parse_file(path: Path, filename: str) -> FileMeta:
    name = filename.lower()
    if name.endswith(".3mf"):
        return parse_3mf(path)
    if name.endswith((".gcode", ".gco", ".g", ".bgcode")):
        if name.endswith(".bgcode"):
            return FileMeta(sliced=True, plates=[Plate(index=1)])  # binary G-code: no text header to read
        return parse_gcode(path)
    raise ValueError(tr("Unknown file type. Use .gcode or .3mf"))


def model_meta(path: Path, filename: str) -> FileMeta:
    """A 3D model to slice in the app: its size and a small picture (STL/OBJ; STEP only by name)."""
    from ..slicer.models import model_info
    meta = FileMeta(sliced=False, model={})
    if filename.lower().endswith((".stl", ".obj")):
        info = model_info(path, filename)
        meta.thumbnail = info.pop("thumbnail", None)
        meta.model = info
    return meta


def thumbnail_of(meta: FileMeta) -> bytes | None:
    for p in meta.plates:
        if p.thumbnail:
            return p.thumbnail
    return meta.thumbnail
