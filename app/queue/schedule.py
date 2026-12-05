"""The owner's day: when is someone there to take finished prints off the plate?

Two modes:
  * "continuous": someone is around all day between ``awake_from`` and ``awake_to`` (hobbyist default).
  * "rounds": the owner walks past the printers at fixed times ("plate-change rounds"), optionally
    only on some weekdays. Between rounds a finished printer waits.

``next_available(t)`` answers "if a print finishes at t, when will its plate be cleared?". The
planner uses it to prefer jobs that finish just before someone comes by, so printers don't sit
finished all night.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from ..i18n import tr

ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]  # Monday = 0


def _hm(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", (s or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(tr("Invalid time: {s} (use HH:MM)", s=repr(s)))
    return int(m.group(1)), int(m.group(2))


def _default_rounds() -> list[dict]:
    return [{"time": t, "days": list(ALL_DAYS)} for t in ("07:30", "12:00", "16:30", "22:00")]


@dataclass
class Schedule:
    mode: str = "continuous"            # "continuous" | "rounds"
    awake_from: str = "07:00"
    awake_to: str = "23:00"
    rounds: list[dict] = field(default_factory=_default_rounds)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Schedule":
        d = d or {}
        s = cls(
            mode=d.get("mode", "continuous"),
            awake_from=d.get("awake_from", "07:00"),
            awake_to=d.get("awake_to", "23:00"),
            rounds=d.get("rounds", _default_rounds()),
        )
        s.validate()
        return s

    def validate(self):
        if self.mode not in ("continuous", "rounds"):
            raise ValueError(tr("Unknown planning"))
        _hm(self.awake_from), _hm(self.awake_to)
        clean = []
        for r in self.rounds:
            h, m = _hm(r.get("time", ""))
            days = sorted({int(x) for x in r.get("days", ALL_DAYS) if 0 <= int(x) <= 6})
            if days:
                clean.append({"time": f"{h:02d}:{m:02d}", "days": days})
        clean.sort(key=lambda r: r["time"])
        self.rounds = clean
        if self.mode == "rounds" and not self.rounds:
            raise ValueError(tr("Add at least one time for plate changes"))

    def to_dict(self) -> dict:
        return asdict(self)

    # ---- queries -----------------------------------------------------
    def is_awake(self, t: float) -> bool:
        dt = datetime.fromtimestamp(t)
        now = dt.hour * 60 + dt.minute
        a = _hm(self.awake_from)
        b = _hm(self.awake_to)
        a, b = a[0] * 60 + a[1], b[0] * 60 + b[1]
        if a == b:
            return True
        return a <= now < b if a < b else (now >= a or now < b)

    def next_available(self, t: float) -> float:
        """Earliest time >= t at which someone clears a finished plate."""
        if self.mode == "rounds" and self.rounds:
            nxt = self.next_round(t)
            if nxt is not None:
                return nxt
        if self.is_awake(t):
            return t
        dt = datetime.fromtimestamp(t)
        h, m = _hm(self.awake_from)
        cand = dt.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand.timestamp() < t:
            cand += timedelta(days=1)
        return cand.timestamp()

    def round_times(self, t0: float, t1: float) -> list[float]:
        """All round times in [t0, t1]."""
        out = []
        day = datetime.fromtimestamp(t0).replace(hour=0, minute=0, second=0, microsecond=0)
        while day.timestamp() <= t1:
            for r in self.rounds:
                if day.weekday() in r["days"]:
                    h, m = _hm(r["time"])
                    ts = day.replace(hour=h, minute=m).timestamp()
                    if t0 <= ts <= t1:
                        out.append(ts)
            day = (day + timedelta(days=1, hours=2)).replace(hour=0)  # robust across DST changes
        return sorted(out)

    def next_round(self, t: float) -> float | None:
        r = self.round_times(t, t + 8 * 86400)
        return r[0] if r else None
