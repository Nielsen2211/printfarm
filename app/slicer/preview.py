"""Layer-by-layer G-code preview data: the browser draws it (static/viewer3d.js), the server only parses once.

A G-code file (or the G-code inside a sliced Bambu .gcode.3mf) is read once into two files in
data/slicer/preview/:

    <key>.json  {"v": 1, "layers": [[z, byte offset, points], ...], "min": [x, y, z], "max": [x, y, z],
                 "bed": [x0, y0, width, depth, height] | null, "types": [...]}
    <key>.bin   per layer: points as float32 x, y pairs, then one uint8 per point, padded to 4 bytes.
                The byte is 0 for "move here without printing", else the kind of line printed
                from the point before (see TYPES).

The browser asks for a few layers at a time, so a phone only loads what it shows.
"""
from __future__ import annotations

import io
import json
import math
import re
import struct
import threading
import zipfile
from pathlib import Path

VERSION = 1
# index = the byte stored per point; the browser colours by it
TYPES = ["move", "outer wall", "inner wall", "infill", "solid infill", "support", "skirt", "bridge", "other"]
# checked in this order: the more specific words first ("solid infill" before "infill")
_KIND = [
    (("bridge",), 7),
    (("solid infill", "top surface", "bottom surface", "ironing", "top/bottom", "skin", "gap infill", "gap fill"), 4),
    (("support", "interface"), 5),
    (("skirt", "brim", "prime tower", "wipe tower"), 6),
    (("outer wall", "external perimeter", "wall-outer", "overhang"), 1),
    (("inner wall", "perimeter", "wall-inner"), 2),
    (("infill", "fill"), 3),
]
LAYER_GAP = 0.03               # a smaller Z step is the same layer (spiral vase mode climbs all the time)
MAX_POINTS = 12_000_000        # stop reading beyond this: a preview, not a simulator
_lock = threading.Lock()


def kind_of(label: str) -> int:
    s = label.strip().lower()
    for words, k in _KIND:
        if any(w in s for w in words):
            return k
    return 8


def open_gcode(path: Path, name: str) -> io.TextIOBase | None:
    """A text stream of the G-code, or None if this file has none we can read."""
    low = name.lower()
    if low.endswith(".gcode"):
        return open(path, "r", encoding="utf-8", errors="replace")
    if low.endswith(".3mf"):
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            return None
        names = sorted((n for n in z.namelist() if re.fullmatch(r"Metadata/plate_\d+\.gcode", n)),
                       key=lambda n: int(re.sub(r"\D", "", n) or 0))
        if not names:
            return None
        return io.TextIOWrapper(z.open(names[0]), encoding="utf-8", errors="replace")
    return None


_BED_KEYS = re.compile(r";\s*(printable_area|bed_shape|printable_height|max_print_height)\s*=\s*(.+)")


def _bed(meta: dict) -> list | None:
    area = meta.get("printable_area") or meta.get("bed_shape")
    if not area:
        return None
    pts = []
    for p in area.split(","):
        try:
            x, y = p.strip().lower().split("x")
            pts.append((float(x), float(y)))
        except ValueError:
            continue
    if len(pts) < 3:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    try:
        h = float((meta.get("printable_height") or meta.get("max_print_height") or "0").split(",")[0])
    except ValueError:
        h = 0.0
    return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys), h]


def parse(stream) -> tuple[list[tuple[float, list[float], bytearray]], dict]:
    """[(z, [x0, y0, x1, y1, ...], kinds)], info. Pure Python; about 1 s per 100k lines on a Pi 4."""
    layers: list[tuple[float, list[float], bytearray]] = []
    meta: dict = {}
    x = y = z = e = 0.0
    abs_xyz, abs_e = True, True
    kind = 8
    cur_xy: list[float] | None = None
    cur_k: bytearray | None = None
    cur_z = None
    pen_down = False                 # is the last stored point where the nozzle is now?
    total = 0
    lo = [math.inf] * 3
    hi = [-math.inf] * 3

    def new_layer(at: float):
        nonlocal cur_xy, cur_k, cur_z, pen_down
        cur_xy, cur_k, cur_z = [], bytearray(), at
        layers.append((at, cur_xy, cur_k))
        pen_down = False

    for raw in stream:
        line = raw.strip()
        if not line:
            continue
        if line[0] == ";":
            if line.startswith(";TYPE:"):
                kind = kind_of(line[6:])
            elif line.startswith("; FEATURE:"):
                kind = kind_of(line[10:])
            else:
                m = _BED_KEYS.match(line)
                if m:
                    meta.setdefault(m.group(1), m.group(2).strip())
            continue
        semi = line.find(";")
        if semi >= 0:
            line = line[:semi]
        parts = line.split()
        if not parts:
            continue
        cmd = parts[0].upper()
        if cmd in ("G0", "G1", "G2", "G3"):
            nx, ny, nz, ne = x, y, z, None
            ci = cj = None
            for p in parts[1:]:
                k = p[0].upper()
                try:
                    v = float(p[1:])
                except ValueError:
                    continue
                if k == "X":
                    nx = v if abs_xyz else x + v
                elif k == "Y":
                    ny = v if abs_xyz else y + v
                elif k == "Z":
                    nz = v if abs_xyz else z + v
                elif k == "E":
                    ne = v
                elif k == "I":
                    ci = v
                elif k == "J":
                    cj = v
            extrude = False
            if ne is not None:
                if abs_e:
                    extrude, e = ne > e + 1e-6, ne
                else:
                    extrude = ne > 1e-6
            moved = nx != x or ny != y
            if extrude and moved:
                if cur_z is None or abs(nz - cur_z) > LAYER_GAP:
                    new_layer(nz)
                if not pen_down:
                    cur_xy += (x, y)
                    cur_k.append(0)
                    pen_down = True
                if cmd in ("G2", "G3") and (ci is not None or cj is not None):
                    for px, py in _arc(x, y, nx, ny, ci or 0.0, cj or 0.0, cmd == "G2"):
                        cur_xy += (px, py)
                        cur_k.append(kind)
                else:
                    cur_xy += (nx, ny)
                    cur_k.append(kind)
                total += 1
                for i, v in enumerate((nx, ny, nz)):
                    if v < lo[i]:
                        lo[i] = v
                    if v > hi[i]:
                        hi[i] = v
                if total >= MAX_POINTS:
                    break
            elif moved or nz != z:
                pen_down = False
            x, y, z = nx, ny, nz
        elif cmd == "G90":
            abs_xyz = True
        elif cmd == "G91":
            abs_xyz = False
        elif cmd == "M82":
            abs_e = True
        elif cmd == "M83":
            abs_e = False
        elif cmd == "G92":
            for p in parts[1:]:
                k = p[0].upper()
                try:
                    v = float(p[1:])
                except ValueError:
                    continue
                if k == "E":
                    e = v
                elif k == "X":
                    x = v
                elif k == "Y":
                    y = v
                elif k == "Z":
                    z = v
    # the rest of the file (the settings block at the end) may hold the bed size
    for raw in stream:
        if raw.startswith(";"):
            m = _BED_KEYS.match(raw.strip())
            if m:
                meta.setdefault(m.group(1), m.group(2).strip())
    layers = [ly for ly in layers if len(ly[2]) > 1]
    layers.sort(key=lambda ly: ly[0])
    merged: list[tuple[float, list[float], bytearray]] = []
    for ly in layers:              # the same height met twice (after a z-hop): one layer
        if merged and abs(merged[-1][0] - ly[0]) <= LAYER_GAP:
            merged[-1][1].extend(ly[1])
            merged[-1][2].extend(ly[2])
        else:
            merged.append(ly)
    info = {"min": [round(v, 3) for v in lo] if merged else [0, 0, 0],
            "max": [round(v, 3) for v in hi] if merged else [0, 0, 0], "bed": _bed(meta)}
    return merged, info


def _arc(x0, y0, x1, y1, i, j, cw):
    cx, cy = x0 + i, y0 + j
    r = math.hypot(i, j)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if cw:
        if a1 >= a0:
            a1 -= 2 * math.pi
    elif a1 <= a0:
        a1 += 2 * math.pi
    sweep = a1 - a0
    n = max(2, min(64, int(abs(sweep) * r / 1.0) + 1))   # about one point per mm
    for s in range(1, n):
        a = a0 + sweep * s / n
        yield cx + r * math.cos(a), cy + r * math.sin(a)
    yield x1, y1


def write(layers, info, bin_path: Path, json_path: Path):
    idx = []
    off = 0
    tmp = bin_path.with_suffix(".tmp")
    with open(tmp, "wb") as fh:
        for z, xy, kinds in layers:
            n = len(kinds)
            fh.write(struct.pack(f"<{2 * n}f", *xy))
            pad = (-n) % 4
            fh.write(bytes(kinds) + b"\0" * pad)
            idx.append([round(z, 3), off, n])
            off += n * 8 + n + pad
    tmp.replace(bin_path)
    json_path.write_text(json.dumps({"v": VERSION, "layers": idx, "types": TYPES, **info}, separators=(",", ":")))


class Previews:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _key(self, fid: int, path: Path) -> str:
        st = path.stat()
        return f"{fid}-{st.st_size}-{st.st_mtime_ns}"

    def index(self, fid: int, path: Path, name: str) -> dict | None:
        """The layer index, parsing the file the first time. None if the file has no G-code we can read."""
        key = self._key(fid, path)
        jp, bp = self.root / f"{key}.json", self.root / f"{key}.bin"
        with _lock:
            if not (jp.exists() and bp.exists()):
                stream = open_gcode(path, name)
                if stream is None:
                    return None
                with stream:
                    layers, info = parse(stream)
                self.root.mkdir(parents=True, exist_ok=True)
                for old in self.root.glob(f"{fid}-*"):      # an older version of the same file
                    old.unlink(missing_ok=True)
                write(layers, info, bp, jp)
            data = json.loads(jp.read_text())
        data["key"] = key
        return data

    def chunk(self, fid: int, path: Path, start: int, end: int) -> bytes:
        key = self._key(fid, path)
        jp, bp = self.root / f"{key}.json", self.root / f"{key}.bin"
        if not jp.exists():
            return b""
        layers = json.loads(jp.read_text())["layers"]
        start, end = max(0, start), min(len(layers), end)
        if start >= end:
            return b""
        a = layers[start][1]
        last = layers[end - 1]
        n = last[2]
        b = last[1] + n * 9 + ((-n) % 4)
        with open(bp, "rb") as fh:
            fh.seek(a)
            return fh.read(b - a)

    def prune(self, keep_ids: set[int]):
        """Drop previews of files that are gone from the library."""
        if not self.root.exists():
            return
        for p in self.root.iterdir():
            try:
                fid = int(p.name.split("-", 1)[0])
            except ValueError:
                continue
            if fid not in keep_ids:
                p.unlink(missing_ok=True)
