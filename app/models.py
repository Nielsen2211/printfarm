"""Shared data types: one normalized printer state for every printer brand."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import Enum


class Status(str, Enum):
    OFFLINE = "offline"      # cannot reach the printer
    IDLE = "idle"            # ready, nothing on the plate (as far as we know)
    PREPARING = "preparing"  # heating, levelling, slicing on the printer
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"    # print done; plate may need clearing
    FAILED = "failed"        # print failed or was cancelled
    ERROR = "error"          # printer reports an error and cannot print


ACTIVE_STATUSES = {Status.PREPARING, Status.PRINTING, Status.PAUSED}


@dataclass
class PrinterState:
    status: Status = Status.OFFLINE
    progress: float | None = None        # 0..100
    remaining_s: int | None = None       # seconds left of the current job
    job_name: str | None = None
    layer: int | None = None
    total_layers: int | None = None
    nozzle_temp: float | None = None
    nozzle_target: float | None = None
    bed_temp: float | None = None
    bed_target: float | None = None
    chamber_temp: float | None = None
    error: str | None = None             # human-readable error/warning
    # Explained printer codes, worst first: {code, severity, harmless, link, official, en: {title, text, steps}, da: {...}}
    # (see adapters/bambu_errors.py). The UI shows them in the printer window; other brands may fill it too.
    alerts: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)  # brand-specific details (e.g. AMS)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        return d


class AdapterError(Exception):
    """Raised by adapters when a command cannot be carried out."""
