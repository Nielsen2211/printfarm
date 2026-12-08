"""Which printer models can print a file sliced for another model, without slicing it again.

Only Bambu Lab models that share the build volume (256 x 256 x 256 mm), the CoreXY motion, the hotend
and the start G-code family are matched. Everything else must be the same model (or the queue item says
"May print on any printer model").

- P1P and P1S: the same machine apart from the enclosure. Their G-code runs on each other.
- X1, X1 Carbon and X1E: the same machine (X1E adds a heated chamber that the others ignore).
- A P1 file also runs on the X1 series: its G-code uses nothing the X1 lacks.
- An X1 file is NOT sent to a P1: its start G-code calls the lidar, which the P1 does not have.
- A1, A1 mini, H2D, H2S and P2S have another bed, size, motion or start G-code: same model only.
"""
from __future__ import annotations

import re

# Names in sliced files and printer settings → one short key.
_ALIASES = {
    "x1carbon": "x1c", "x1c": "x1c", "x1": "x1", "x1e": "x1e",
    "p1p": "p1p", "p1s": "p1s", "a1": "a1", "a1mini": "a1mini", "a1m": "a1mini",
    "h2d": "h2d", "h2dpro": "h2dpro", "h2s": "h2s", "h2c": "h2c", "p2s": "p2s",
}
_BAMBU = set(_ALIASES.values())   # known Bambu models: never matched by name alone ("A1" is not an "A1 mini")

# File sliced for key → printer models that may print it as it is (the model itself is always fine).
_RUNS_ON = {
    "p1p": {"p1s", "x1", "x1c", "x1e"},
    "p1s": {"p1p", "x1", "x1c", "x1e"},
    "x1": {"x1c", "x1e"},
    "x1c": {"x1", "x1e"},
    "x1e": {"x1", "x1c"},
}


def model_key(name: str) -> str:
    """"Bambu Lab X1 Carbon" → "x1c", "P1S" → "p1s"; other names lower case without spaces or dashes."""
    s = re.sub(r"^(bambu\s*lab|bambulab|bbl)\s*", "", (name or "").strip(), flags=re.I)
    s = re.sub(r"[\s_\-]+", "", s.lower())
    return _ALIASES.get(s, s)


def runs_on(sliced_for: str, printer_model: str) -> bool:
    """Can a file sliced for ``sliced_for`` print on ``printer_model`` without slicing it again?"""
    a, b = model_key(sliced_for), model_key(printer_model)
    if not a or not b or a == b:
        return True
    if a in _BAMBU or b in _BAMBU:         # a known Bambu model: only the table counts
        return b in _RUNS_ON.get(a, set())
    return a in b or b in a                 # other brands: as before, "MK4" fits "MK4S" and the other way
