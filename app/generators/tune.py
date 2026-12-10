"""Changing a setting per section of a calibration tower, after OrcaSlicer made the G-code.

A tower from the generators is cut into sections (a base of ``base`` mm, then ``section`` mm per section). The file's
library entry carries a ``tune`` description; when the slicer made G-code from it (by hand or in the queue),
``apply()`` changes the G-code so each section prints with its own value:

- ``temp``: ``M104 S<value>`` where a section starts; the slicer's own later M104 lines inside the tower get the
  section's value too (OrcaSlicer sets the normal temperature again at layer 2).
- ``flow``: every extruding move in a section pushes ``value`` % of the filament the slicer planned.
- ``pause``: one pause for a filament change at the first layer above ``base`` (labels with letters in another
  colour on a printer with one nozzle): ``M600``, ``PAUSE`` on Klipper, ``M400 U1`` on Bambu Lab printers.
- ``retract``: every retraction in a section pulls back ``value`` mm instead of the slicer's length; the next
  un-retract pushes back exactly what was pulled, so no filament goes missing.

Works for relative (M83) and absolute (M82) extrusion and for OrcaSlicer's plain and Bambu G-code. A Bambu
``.gcode.3mf`` keeps its G-code in ``Metadata/plate_N.gcode`` with an MD5 file next to it, which is written again.
"""
from __future__ import annotations

import hashlib
import math
import re
import shutil
import zipfile
from pathlib import Path

from ..i18n import tr

KINDS = ("temp", "flow", "retract", "pause")
MARK = "; Spoolmill tower"

_Z = re.compile(r"^;\s*(?:Z|Z_HEIGHT):\s*([0-9.]+)")
_MOVE = re.compile(r"^(G[0-3])(?=\s|$|;)", re.I)
_WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_TEMP = re.compile(r"^(M10[49])\b(.*)$", re.I)
_RETRACT_LEN = re.compile(r"^;\s*retraction_length\s*=\s*([0-9.]+)", re.M)


class TuneError(Exception):
    """The G-code can't be changed for this tower; the text is for the person."""


def clean(spec: dict | None) -> dict | None:
    """Check a tune description from a file's metadata; None when there is none."""
    if not isinstance(spec, dict) or spec.get("kind") not in KINDS:
        return None
    try:
        base, section = float(spec["base"]), float(spec["section"])
        values = [float(v) for v in spec["values"]][:40]
    except (KeyError, TypeError, ValueError):
        return None
    if not values or section <= 0 or base < 0:
        return None
    return {"kind": spec["kind"], "base": base, "section": section, "values": values}


def section_of(z: float, spec: dict) -> int | None:
    """The section a layer with its top at ``z`` belongs to, or None for the base."""
    rel = z - spec["base"]
    if rel <= 1e-3:
        return None
    s = math.ceil(rel / spec["section"] - 1e-3) - 1
    return max(0, min(s, len(spec["values"]) - 1))


def _num(v: float) -> str:
    s = f"{v:.5f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _set_e(line: str, value: float) -> str:
    code, sep, comment = line.partition(";")
    code = re.sub(r"E\s*[-+]?(?:\d+\.?\d*|\.\d+)", "E" + _num(value), code, count=1, flags=re.I)
    return code + sep + comment


def _fmt_value(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else _num(v)


def pause_command(text: str) -> str:
    """How this G-code's printer pauses for a filament change."""
    head = text[:200_000]
    if re.search(r"^;\s*gcode_flavor\s*=\s*klipper", head, re.M | re.I):
        return "PAUSE"
    if re.search(r"^;\s*printer_model\s*=\s*Bambu Lab", head, re.M) or "; BambuStudio" in head:
        return "M400 U1"
    return "M600"


def process(lines: list[str], spec: dict, retract_len: float | None = None,
            pause: str = "M600") -> tuple[list[str], int]:
    """Change the lines (without line ends). Returns the new lines and how many sections were reached."""
    kind, values = spec["kind"], spec["values"]
    out: list[str] = []
    relative = False
    old_e = new_e = 0.0                 # absolute mode: the slicer's position and ours
    z = 0.0
    layers = 0
    section: int | None = None
    reached: set[int] = set()
    retracted_old = retracted_new = 0.0  # pulled back since the last push (old: as planned, new: as printed)
    base_len = retract_len

    for raw in lines:
        line = raw.rstrip("\r")
        s = line.strip()
        up = s.upper()
        m = _Z.match(s)
        if m:
            z = float(m.group(1))
            layers += 1
            out.append(line)
            new = section_of(z, spec) if layers > 1 else None
            if new is not None and new != section:
                reached.add(new)
                if kind == "pause":
                    if new == 0:
                        out.append(f"{pause} {MARK}: change the filament for the letters")
                elif kind == "temp":
                    out.append(f"M104 S{_fmt_value(values[new])} {MARK}: section {new + 1}")
                else:
                    out.append(f"{MARK}: section {new + 1}, {kind} {_fmt_value(values[new])}")
            section = new
            continue
        if up.startswith("M83"):
            relative = True
        elif up.startswith("M82"):
            relative = False
        elif up.startswith("G92"):
            words = dict((k.upper(), float(v)) for k, v in _WORD.findall(s.split(";")[0][3:]))
            if "E" in words:
                old_e = new_e = words["E"]
        if kind == "temp":
            t = _TEMP.match(s)
            if t and section is not None and re.search(r"\bS\s*\d", t.group(2), re.I):
                line = re.sub(r"S\s*\d+(?:\.\d+)?", f"S{_fmt_value(values[section])}", line, count=1, flags=re.I)
            out.append(line)
            continue
        mv = _MOVE.match(s)
        if not mv:
            out.append(line)
            continue
        words = {k.upper(): float(v) for k, v in _WORD.findall(s.split(";")[0][len(mv.group(1)):])}
        if "E" not in words:
            out.append(line)
            continue
        delta = words["E"] if relative else words["E"] - old_e
        moves_xy = any(k in words for k in ("X", "Y", "I", "J"))
        new_delta = delta
        if section is not None:
            if kind == "flow" and moves_xy and delta > 0:
                new_delta = delta * values[section] / 100.0
            elif kind == "retract":
                if delta < 0:                        # pulling back (also while wiping)
                    if base_len is None:
                        base_len = -delta if not moves_xy else None
                    factor = values[section] / base_len if base_len else 1.0
                    new_delta = delta * factor
                    retracted_old += -delta
                    retracted_new += -new_delta
                elif not moves_xy and retracted_old > 0:   # pushing back: what was pulled plus any extra
                    extra = delta - retracted_old
                    new_delta = retracted_new + extra
                    retracted_old = retracted_new = 0.0
        elif kind == "retract":
            if delta < 0:
                retracted_old += -delta
                retracted_new += -delta
            elif not moves_xy and retracted_old > 0:
                new_delta = retracted_new + (delta - retracted_old)
                retracted_old = retracted_new = 0.0
        if relative:
            if new_delta != delta:
                line = _set_e(line, new_delta)
        else:
            old_e = words["E"]
            new_e += new_delta
            if abs(new_e - old_e) > 1e-9:
                line = _set_e(line, new_e)
        out.append(line)
    return out, len(reached)


def _retract_len(text: str) -> float | None:
    m = _RETRACT_LEN.search(text)
    if not m:
        return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    return v if v > 0 else None


def apply_text(text: str, spec: dict) -> str:
    spec = clean(spec)
    if not spec:
        return text
    rl = _retract_len(text) if spec["kind"] == "retract" else None
    if spec["kind"] == "retract" and rl is None and not re.search(r"^G1\s+E-", text, re.M | re.I):
        raise TuneError(tr("Turn on retraction in the slicer settings: the retraction tower needs it."))
    if spec["kind"] == "retract" and re.search(r"^\s*G10\b", text, re.M):
        raise TuneError(tr("This printer uses firmware retraction (G10). Set the length on the printer instead."))
    lines, reached = process(text.split("\n"), spec, rl, pause_command(text))
    if not reached:
        raise TuneError(tr("The tower's sections weren't found in the G-code."))
    return "\n".join(lines)


def apply(path: Path, spec: dict) -> None:
    """Change a sliced file in place: ``.gcode`` or a ``.gcode.3mf`` with plate G-code inside."""
    path = Path(path)
    if path.suffix.lower() == ".gcode":
        text = path.read_text("utf-8", errors="surrogateescape")
        path.write_text(apply_text(text, spec), "utf-8", errors="surrogateescape")
        return
    if path.suffix.lower() != ".3mf":
        return
    tmp = path.with_suffix(".tuned.3mf")
    changed = False
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        names = zin.namelist()
        gcodes = {n: zin.read(n) for n in names if re.fullmatch(r"Metadata/plate_\d+\.gcode", n)}
        new = {}
        for n, data in gcodes.items():
            text = data.decode("utf-8", errors="surrogateescape")
            new[n] = apply_text(text, spec).encode("utf-8", errors="surrogateescape")
            changed = True
        for info in zin.infolist():
            n = info.filename
            if n in new:
                zout.writestr(info, new[n])
            elif n.endswith(".gcode.md5") and n[:-4] in new:
                zout.writestr(info, hashlib.md5(new[n[:-4]]).hexdigest().upper())
            else:
                zout.writestr(info, zin.read(n))
    if not changed:
        tmp.unlink(missing_ok=True)
        raise TuneError(tr("The tower's sections weren't found in the G-code."))
    shutil.move(str(tmp), str(path))
