"""Small helpers for printers that only tell us their firmware version (updated on their own screen)."""
from __future__ import annotations

import re

_KEY = re.compile(r"^(firmware_?version|fw_?ver(sion)?|soft_?version|software_?version|sw_?ver(sion)?|firmware)$", re.I)
_SW = re.compile(r"(?:printer\s+)?sw\s*ver\s*:\s*([^;]+)", re.I)


def find_version(*sources, depth: int = 3) -> str:
    """The first firmware-looking version in the given dicts (searched a few levels deep), or ""."""
    def walk(d, level):
        if not isinstance(d, dict) or level > depth:
            return ""
        for k, v in d.items():
            if isinstance(k, str) and _KEY.match(k) and isinstance(v, (str, int, float)) and str(v).strip():
                return str(v).strip()
        for k, v in d.items():
            if isinstance(k, str) and k.lower() in ("modelversion", "model_version") and isinstance(v, str):
                m = _SW.search(v)
                if m and m.group(1).strip():
                    return m.group(1).strip()
        for v in d.values():
            found = walk(v, level + 1)
            if found:
                return found
        return ""
    for s in sources:
        v = walk(s, 0)
        if v:
            return v
    return ""


def screen_firmware(version: str, name: str = "Printer") -> dict:
    """firmware() answer for a printer that updates itself from its screen."""
    comps = [{"id": "firmware", "name": name, "version": version, "latest": None, "update": None,
              "can_install": False, "note": ""}] if version else []
    return {"components": comps, "busy": False}
