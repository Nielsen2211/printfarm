"""Slicing for the print queue: a 3D model (or a .3mf project without G-code) in the queue is sliced when a printer
gets the job, with that printer's own choices (the last ones from the slice dialog, or the best presets and the spool
in it). Results are kept in the library and found again by a key, so the next copy or the next order with the same
printer preset, filament and settings prints right away.

The queue only knows the two calls ``can_slice()`` and ``prepare()`` (see ``QueueService.set_slicer``).
"""
from __future__ import annotations

import hashlib
import json
import time

from ..i18n import tr
from .engine import SlicerError

MODEL_EXTS = (".stl", ".obj", ".step", ".stp")
FAILED_KEEP_S = 30 * 60      # a failed slice is not tried again for this long (the item is put on hold anyway)


def needs_slicing(it: dict) -> bool:
    """A queue item (or library file view) that has to be sliced before it can print."""
    ext = (it.get("ext") or "").lower()
    return ext in MODEL_EXTS or (ext == ".3mf" and not it.get("sliced"))


class AutoSlice:
    def __init__(self, svc, library, is_on):
        self.svc, self.library, self.is_on = svc, library, is_on
        self._failed: dict[str, tuple[float, str]] = {}

    # ------------------------------------------------------------ choices
    def choice(self, pid: int) -> dict | None:
        """What this printer slices with: presets, filament and own settings. None when no preset fits it."""
        o = self.svc.options(pid)
        if not o.get("machine") or not o.get("process") or not o.get("filament"):
            return None
        spool = o.get("spool")
        return {"machine": o["machine"], "process": o["process"], "filament": o["filament"],
                "supports": o.get("supports") or "off", "infill": o.get("infill"), "walls": o.get("walls"),
                "brim": o.get("brim") or "auto", "extra": o.get("extra") or {}, "spool_id": spool["id"] if spool else None,
                "spool_temps": [spool.get("extruder_temp"), spool.get("bed_temp")] if spool else None,
                "output": o.get("output")}

    @staticmethod
    def key(f: dict, plate: int, c: dict) -> str:
        raw = json.dumps({"file": f.get("sha256") or f["id"], "plate": plate,
                          **{k: c.get(k) for k in ("machine", "process", "filament", "supports", "infill", "walls",
                                                   "brim", "extra", "spool_temps", "output")}}, sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def cached(self, key: str) -> int | None:
        fid = self.library.by_key(key)
        f = self.library.get(fid) if fid else None
        return fid if f and self.library.path(f).exists() else None

    # ------------------------------------------------------------ the queue's two calls
    def can_slice(self, pv: dict, it: dict) -> tuple[bool, str | None]:
        if not self.is_on():
            return False, tr("Slice the file first")
        if not self.svc.engine.find():
            return False, tr("Install OrcaSlicer to slice in the queue (Settings → Slicer)")
        try:
            c = self.choice(pv["id"])
        except Exception:  # noqa: BLE001
            c = None
        if not c:
            return False, tr("No OrcaSlicer profile fits this printer")
        return True, None

    def prepare(self, pv: dict, it: dict) -> tuple[str, object]:
        """("ready", sliced file id) | ("slicing", job id) | ("failed", reason)."""
        f = self.library.get(it["file_id"])
        if not f:
            return "failed", tr("File not found")
        c = self.choice(pv["id"])
        if not c:
            return "failed", tr("No OrcaSlicer profile fits this printer")
        plate = (it.get("plate") or 1) if f["ext"] == ".3mf" else 0     # 0: OrcaSlicer slices all plates
        key = self.key(f, plate, c)
        fid = self.cached(key)
        if fid:
            return "ready", fid
        for j in self.svc.jobs:
            if j.get("auto_key") == key and j["status"] in ("waiting", "slicing"):
                return "slicing", j["id"]
            if j.get("auto_key") == key and j["status"] == "done" and j.get("result_id"):
                return "ready", j["result_id"]
        bad = self._failed.get(key)
        if bad and time.time() - bad[0] < FAILED_KEEP_S:
            return "failed", bad[1]
        try:
            j = self.svc.submit(f["id"], c["machine"], c["process"], c["filament"], pv["id"], c["supports"], c["infill"],
                                1, plate, False, walls=c["walls"], brim=c["brim"], extra=c["extra"],
                                spool_id=c["spool_id"], auto_key=key, remember=False)
        except SlicerError as e:
            self._failed[key] = (time.time(), str(e))
            return "failed", str(e)
        return "slicing", j["id"]

    def job_failed(self, job_id: int) -> str | None:
        """The reason a slice job failed (and remember it), or None while it runs or when it went well."""
        j = next((x for x in self.svc.jobs if x["id"] == job_id), None)
        if j is None:
            return tr("The slice was lost. Trying again.")
        if j["status"] in ("failed", "cancelled"):
            reason = j.get("error") or tr("Cancelled")
            if j.get("auto_key"):
                self._failed[j["auto_key"]] = (time.time(), reason)
            return reason
        return None
