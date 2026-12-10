"""How wide a line of text is in OpenSCAD, so labels can pick a text size that fits.

OpenSCAD before 2025 can't measure text, so Spoolmill does it: the labels use Liberation Sans Bold, which has the
same letter widths as Helvetica/Arial Bold. The widths below are Helvetica-Bold's (per 1000 units of the em, from
the standard Adobe metrics), and OpenSCAD's ``size`` makes an em of ``size * EM`` mm (measured: ten "H" at size 10
are 96 mm wide; a capital letter is about 0.96 x size high).
"""
from __future__ import annotations

EM = 1.334          # mm of em per unit of OpenSCAD's text size
CAP = 0.96          # capital letter height per unit of size
DEFAULT = 600

_W = {
    " ": 278, "!": 333, '"': 474, "#": 556, "$": 556, "%": 889, "&": 722, "'": 238, "(": 333, ")": 333, "*": 389,
    "+": 584, ",": 278, "-": 333, ".": 278, "/": 278, ":": 333, ";": 333, "<": 584, "=": 584, ">": 584, "?": 611,
    "@": 975, "[": 333, "\\": 278, "]": 333, "^": 584, "_": 556, "`": 333, "{": 389, "|": 280, "}": 389, "~": 584,
    "A": 722, "B": 722, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778, "H": 722, "I": 278, "J": 556, "K": 722,
    "L": 611, "M": 833, "N": 722, "O": 778, "P": 667, "Q": 778, "R": 722, "S": 667, "T": 611, "U": 722, "V": 667,
    "W": 944, "X": 667, "Y": 667, "Z": 611,
    "a": 556, "b": 611, "c": 556, "d": 611, "e": 556, "f": 333, "g": 611, "h": 611, "i": 278, "j": 278, "k": 556,
    "l": 278, "m": 889, "n": 611, "o": 611, "p": 611, "q": 611, "r": 389, "s": 556, "t": 333, "u": 611, "v": 556,
    "w": 778, "x": 556, "y": 556, "z": 500,
    "æ": 889, "ø": 611, "å": 556, "Æ": 1000, "Ø": 778, "Å": 722, "°": 400, "µ": 611, "×": 584, "±": 584,
    "é": 556, "è": 556, "ä": 556, "ö": 611, "ü": 611, "Ä": 722, "Ö": 778, "Ü": 722, "ß": 611, "€": 556,
}
for _c in "0123456789":
    _W[_c] = 556


def width(text: str, size: float) -> float:
    """The width in mm of ``text`` at OpenSCAD text size ``size``."""
    return sum(_W.get(c, DEFAULT) for c in text) / 1000.0 * EM * size


def fit(text: str, max_size: float, max_width: float, min_size: float = 1.5) -> float:
    """The biggest size up to ``max_size`` at which ``text`` fits in ``max_width`` (never below ``min_size``)."""
    w1 = width(text, 1.0)
    if not text or w1 <= 0:
        return round(max_size, 2)
    return round(max(min_size, min(max_size, max_width / w1)), 2)
