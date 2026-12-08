"""3D models (STL/OBJ) in the library: size, triangle count and a small shaded picture, in pure Python."""
from __future__ import annotations

import math
import random
import struct
import zlib
from pathlib import Path

MAX_TRIANGLES = 40_000          # for the picture; bigger models are sampled
THUMB = 256


def read_triangles(path: Path, limit: int | None = None, name: str | None = None) -> tuple[list, int]:
    """(triangles, total count). Each triangle is three (x, y, z). Raises ValueError for unreadable files."""
    name = (name or path.name).lower()
    if name.endswith(".stl"):
        return _stl(path, limit)
    if name.endswith(".obj"):
        return _obj(path, limit)
    raise ValueError("unsupported")


def _sample(n: int, limit: int | None):
    if not limit or n <= limit:
        return None
    return set(random.Random(n).sample(range(n), limit))


def _stl(path: Path, limit: int | None):
    size = path.stat().st_size
    with open(path, "rb") as fh:
        head = fh.read(84)
        if len(head) == 84:
            n = struct.unpack_from("<I", head, 80)[0]
            if 84 + n * 50 == size:
                keep = _sample(n, limit)
                tris = []
                for i in range(n):
                    rec = fh.read(50)
                    if len(rec) < 50:
                        break
                    if keep is None or i in keep:
                        v = struct.unpack_from("<9f", rec, 12)
                        tris.append(((v[0], v[1], v[2]), (v[3], v[4], v[5]), (v[6], v[7], v[8])))
                return tris, n
    # ASCII STL
    tris, cur = [], []
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("vertex"):
                parts = s.split()
                try:
                    cur.append((float(parts[1]), float(parts[2]), float(parts[3])))
                except (IndexError, ValueError):
                    raise ValueError("bad STL") from None
                if len(cur) == 3:
                    tris.append(tuple(cur))
                    cur = []
    if not tris:
        raise ValueError("empty STL")
    total = len(tris)
    keep = _sample(total, limit)
    if keep is not None:
        tris = [t for i, t in enumerate(tris) if i in keep]
    return tris, total


def _obj(path: Path, limit: int | None):
    verts, tris = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                try:
                    verts.append((float(p[1]), float(p[2]), float(p[3])))
                except (IndexError, ValueError):
                    continue
            elif line.startswith("f "):
                idx = []
                for tok in line.split()[1:]:
                    try:
                        i = int(tok.split("/")[0])
                    except ValueError:
                        continue
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(idx) - 1):
                    try:
                        tris.append((verts[idx[0]], verts[idx[k]], verts[idx[k + 1]]))
                    except IndexError:
                        continue
    if not tris:
        raise ValueError("empty OBJ")
    total = len(tris)
    keep = _sample(total, limit)
    if keep is not None:
        tris = [t for i, t in enumerate(tris) if i in keep]
    return tris, total


def bounds(tris) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    xs = [v[0] for t in tris for v in t]
    ys = [v[1] for t in tris for v in t]
    zs = [v[2] for t in tris for v in t]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def model_info(path: Path, name: str | None = None) -> dict:
    """{"size_mm": [x, y, z], "triangles": n, "thumbnail": png bytes | None}; {} when it can't be read."""
    try:
        tris, total = read_triangles(path, MAX_TRIANGLES, name)
    except (OSError, ValueError, struct.error):
        return {}
    if not tris:
        return {}
    lo, hi = bounds(tris)
    info = {"size_mm": [round(hi[i] - lo[i], 1) for i in range(3)], "triangles": total}
    try:
        info["thumbnail"] = render(tris, lo, hi)
    except (ValueError, ZeroDivisionError, OverflowError):
        info["thumbnail"] = None
    return info


def render(tris, lo, hi, size: int = THUMB) -> bytes:
    """A flat-shaded picture seen from the front-right and a little above, as PNG."""
    cx, cy, cz = ((lo[i] + hi[i]) / 2 for i in range(3))
    yaw, pitch = math.radians(-35), math.radians(30)
    cyw, syw, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)

    def view(v):
        x, y, z = v[0] - cx, v[1] - cy, v[2] - cz
        x, y = x * cyw - y * syw, x * syw + y * cyw          # turn around Z (up)
        y, z = y * cp - z * sp, y * sp + z * cp              # tilt: look down a little
        return x, z, y                                      # screen x, screen y (up), depth (bigger = further)

    pts = [tuple(view(v) for v in t) for t in tris]
    sx = [p[0] for t in pts for p in t]
    sy = [p[1] for t in pts for p in t]
    span = max(max(sx) - min(sx), max(sy) - min(sy)) or 1.0
    scale = (size * 0.86) / span
    ox = size / 2 - (max(sx) + min(sx)) / 2 * scale
    oy = size / 2 + (max(sy) + min(sy)) / 2 * scale
    light = (0.35, 0.6, -0.72)
    ln = math.sqrt(sum(c * c for c in light))
    light = tuple(c / ln for c in light)
    zbuf = [math.inf] * (size * size)
    img = bytearray(size * size * 4)              # transparent background
    base = (0x6D, 0x64, 0xE8)          # the app's violet, readable on light and dark
    for (a, b, c) in pts:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl == 0:
            continue
        shade = abs(nx * light[0] + ny * light[1] + nz * light[2]) / nl
        k = 0.35 + 0.65 * shade
        col = (int(base[0] * k), int(base[1] * k), int(base[2] * k))
        x0, y0 = ox + a[0] * scale, oy - a[1] * scale
        x1, y1 = ox + b[0] * scale, oy - b[1] * scale
        x2, y2 = ox + c[0] * scale, oy - c[1] * scale
        minx, maxx = max(int(min(x0, x1, x2)), 0), min(int(max(x0, x1, x2)) + 1, size - 1)
        miny, maxy = max(int(min(y0, y1, y2)), 0), min(int(max(y0, y1, y2)) + 1, size - 1)
        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(den) < 1e-9:
            continue
        for py in range(miny, maxy + 1):
            fy = py + 0.5
            for px in range(minx, maxx + 1):
                fx = px + 0.5
                w0 = ((y1 - y2) * (fx - x2) + (x2 - x1) * (fy - y2)) / den
                if w0 < 0:
                    continue
                w1 = ((y2 - y0) * (fx - x2) + (x0 - x2) * (fy - y2)) / den
                if w1 < 0 or w0 + w1 > 1:
                    continue
                d = w0 * a[2] + w1 * b[2] + (1 - w0 - w1) * c[2]
                i = py * size + px
                if d < zbuf[i]:
                    zbuf[i] = d
                    j = i * 4
                    img[j:j + 4] = bytes((col[0], col[1], col[2], 255))
    return png(img, size, size)


def png(rgba: bytes, w: int, h: int) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def check_place(place) -> dict | None:
    """Validate {"m": 3x3 matrix (9 numbers, row by row), "c": [x, y]} from the plate view; None if unusable."""
    if not isinstance(place, dict):
        return None
    try:
        m = [float(x) for x in place.get("m") or []]
        c = [float(x) for x in place.get("c") or []]
    except (TypeError, ValueError):
        return None
    if len(m) != 9 or len(c) != 2 or not all(math.isfinite(x) for x in m + c):
        return None
    det = (m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6])
           + m[2] * (m[3] * m[7] - m[4] * m[6]))
    if not (1e-6 <= det <= 1e6):       # no mirroring, no flattening; scale 1 % .. 10000 %
        return None
    return {"m": m, "c": c}


def place_mesh(src: Path, name: str, dest: Path, place: dict) -> tuple[list[float], list[float]]:
    """Turn and scale a model as in the plate view, put its middle at place["c"] and its bottom on z = 0.

    Writes a binary STL. Returns the (min, max) corners on the plate. The browser does the same sums
    (static/viewer3d.js transformed()), so the slice lands where the person put it."""
    tris, _ = read_triangles(src, None, name)
    if not tris:
        raise ValueError("empty model")
    m = place["m"]
    pts = [(m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z)
           for t in tris for (x, y, z) in t]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    dx = place["c"][0] - (lo[0] + hi[0]) / 2
    dy = place["c"][1] - (lo[1] + hi[1]) / 2
    dz = -lo[2]
    out = bytearray(b"Spoolmill placed model".ljust(80, b" "))
    out += struct.pack("<I", len(tris))
    rec = struct.Struct("<12fH")
    for i in range(0, len(pts), 3):
        a, b, c = pts[i], pts[i + 1], pts[i + 2]
        out += rec.pack(0, 0, 0, a[0] + dx, a[1] + dy, a[2] + dz, b[0] + dx, b[1] + dy, b[2] + dz,
                        c[0] + dx, c[1] + dy, c[2] + dz, 0)
    dest.write_bytes(bytes(out))
    return [lo[0] + dx, lo[1] + dy, 0.0], [hi[0] + dx, hi[1] + dy, hi[2] + dz]


def cube_stl(mm: float = 20.0) -> bytes:
    """A small binary STL cube, for the slicer self-test."""
    s = mm
    v = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0), (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    out = bytearray(b"Spoolmill test cube".ljust(80, b" "))
    out += struct.pack("<I", len(faces))
    for f in faces:
        out += struct.pack("<3f", 0, 0, 0)
        for i in f:
            out += struct.pack("<3f", *v[i])
        out += b"\x00\x00"
    return bytes(out)
