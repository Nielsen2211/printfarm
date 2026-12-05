"""Which queued job should a free printer print, and what will the next days look like?

Pure functions (no database, no printers) so the dispatcher and the plan view use exactly the
same decision, and both are easy to test.

Decision for one free printer at time ``now``:
  1. Keep only items this printer can print (``fits``).
  2. Keep only the highest priority among them.
  3. Look at the first ``WINDOW`` of those in queue order and pick the one with the lowest
     score = minutes the finished print would wait for someone + ``SKIP_PENALTY_S`` per place it
     jumps ahead in the queue. So the queue order is followed, unless another job fits the
     owner's day much better (e.g. a 9 h job at 22:00 instead of a 1 h job that would sit
     finished all night).
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Callable

from .schedule import Schedule

WINDOW = 8
SKIP_PENALTY_S = 30 * 60
DEFAULT_DURATION_S = 2 * 3600   # used when a file has no time estimate
HORIZON_S = 48 * 3600

Fits = Callable[[dict, dict], "tuple[bool, str | None]"]


def item_duration(item: dict) -> int:
    return int(item.get("est_time_s") or DEFAULT_DURATION_S)


def wait_after(schedule: Schedule, start: float, duration: float) -> float:
    end = start + duration
    return schedule.next_available(end) - end


def pick(printer: dict, items: list[dict], now: float, schedule: Schedule, fits: Fits,
         remaining: dict[int, int] | None = None) -> dict | None:
    """Pick the queue item ``printer`` should start at ``now``. ``items`` must be in queue order."""
    rem = remaining if remaining is not None else {}
    ok = [it for it in items
          if rem.get(it["id"], it["remaining"]) > 0 and not it["held"] and fits(printer, it)[0]]
    if not ok:
        return None
    top = max(it["priority"] for it in ok)
    window = [it for it in ok if it["priority"] == top][:WINDOW]
    best, best_score = None, None
    for i, it in enumerate(window):
        score = wait_after(schedule, now, item_duration(it)) + i * SKIP_PENALTY_S
        if best_score is None or score < best_score:
            best, best_score = it, score
    return best


@dataclass
class Plan:
    now: float
    horizon_s: int
    assignments: list[dict] = field(default_factory=list)  # {printer_id, item_id, start, end, name}
    clears: list[dict] = field(default_factory=list)       # {printer_id, at, finished_at, name}
    idle: list[dict] = field(default_factory=list)          # {printer_id, from}
    eta: dict[int, float | None] = field(default_factory=dict)
    unplanned: list[dict] = field(default_factory=list)     # {printer_id, reason}


def simulate(now: float, printers: list[dict], items: list[dict], schedule: Schedule, fits: Fits,
             horizon_s: int = HORIZON_S) -> Plan:
    """Play the queue forward: printers finish, plates get cleared when the owner is there, the next
    job starts. ``printers`` carry ``plan_state``: one of
    ``free`` | ``busy`` (with ``free_at``) | ``plate`` (finished, waiting to be cleared) | ``off`` (with reason).
    ``items`` carry ``remaining`` (copies not yet started) and ``active_ends`` (end times of copies
    printing now)."""
    plan = Plan(now=now, horizon_s=horizon_s)
    end_limit = now + horizon_s
    heap: list[tuple[float, int]] = []
    by_id = {p["id"]: p for p in printers}
    for p in printers:
        st = p["plan_state"]
        if st == "off":
            plan.unplanned.append({"printer_id": p["id"], "reason": p.get("plan_reason")})
            continue
        if st == "free":
            heapq.heappush(heap, (now, p["id"]))
            continue
        finished = p["free_at"] if st == "busy" else now
        clear = schedule.next_available(max(finished, now))
        plan.clears.append({"printer_id": p["id"], "at": clear, "finished_at": finished,
                            "name": p.get("job_name"), "item_id": p.get("item_id"), "current": True})
        heapq.heappush(heap, (clear, p["id"]))

    remaining = {it["id"]: it["remaining"] for it in items}
    last_end: dict[int, float] = {it["id"]: max(it.get("active_ends") or [0]) for it in items}
    while heap:
        t, pid = heapq.heappop(heap)
        if t > end_limit:
            continue
        p = by_id[pid]
        it = pick(p, items, t, schedule, fits, remaining)
        if it is None:
            plan.idle.append({"printer_id": pid, "from": t})
            continue
        dur = item_duration(it)
        remaining[it["id"]] -= 1
        end = t + dur
        last_end[it["id"]] = max(last_end[it["id"]], end)
        plan.assignments.append({"printer_id": pid, "item_id": it["id"], "start": t, "end": end,
                                 "name": it["name"], "estimated": not it.get("est_time_s")})
        clear = schedule.next_available(end)
        plan.clears.append({"printer_id": pid, "at": clear, "finished_at": end, "name": it["name"],
                            "item_id": it["id"], "current": False})
        heapq.heappush(heap, (clear, pid))

    for it in items:
        if remaining[it["id"]] > 0:
            plan.eta[it["id"]] = None  # not finished within the horizon (or nothing can print it)
        else:
            plan.eta[it["id"]] = last_end[it["id"]] or None
    return plan
