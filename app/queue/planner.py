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


def swaps_left(printer: dict) -> int:
    """Automatic plate swaps a printer can still do: -1 = unlimited, 0 = none (a person clears the plate).
    ``printer["plate_swap"]`` comes from the plate changer module (printer_view); the simulation keeps its own
    count in ``printer["_swaps"]``."""
    if "_swaps" in printer:
        return printer["_swaps"]
    sw = printer.get("plate_swap")
    if not sw:
        return 0
    return -1 if not sw.get("capacity") else int(sw.get("plates_left") or 0)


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
    auto = swaps_left(printer) != 0  # a plate changer frees the printer: nobody has to be there when it ends
    for i, it in enumerate(window):
        score = (0 if auto else wait_after(schedule, now, item_duration(it))) + i * SKIP_PENALTY_S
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
    by_id = {p["id"]: dict(p) for p in printers}
    printers = list(by_id.values())

    def after_print(p: dict, end: float) -> float:
        """When the printer can start again after a print that ends at ``end``."""
        left = swaps_left(p)
        if left == 0:
            if p.get("plate_swap"):  # out of plates: a person refills, then the changer runs again
                cap = int(p["plate_swap"].get("capacity") or 0)
                p["_swaps"] = cap if cap else -1
            return schedule.next_available(end)
        wait = float((p.get("plate_swap") or {}).get("wait_s") or 0)
        if left > 0:
            p["_swaps"] = left - 1
        return end + wait

    for p in printers:
        st = p["plan_state"]
        if st == "off":
            plan.unplanned.append({"printer_id": p["id"], "reason": p.get("plan_reason")})
            continue
        if st == "free":
            heapq.heappush(heap, (now, p["id"]))
            continue
        finished = p["free_at"] if st == "busy" else now
        swapping = st == "plate" and (p.get("plate_swap") or {}).get("swapping")
        auto = (st == "busy" and swaps_left(p) != 0) or bool(swapping)
        if st == "busy":
            clear = after_print(p, finished)
        elif swapping:
            clear = now + float(p["plate_swap"].get("wait_s") or 0)
        else:
            clear = schedule.next_available(now)
        plan.clears.append({"printer_id": p["id"], "at": clear, "finished_at": finished,
                            "name": p.get("job_name"), "item_id": p.get("item_id"), "current": True, "auto": auto})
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
        auto = swaps_left(p) != 0
        clear = after_print(p, end)
        plan.clears.append({"printer_id": pid, "at": clear, "finished_at": end, "name": it["name"],
                            "item_id": it["id"], "current": False, "auto": auto})
        heapq.heappush(heap, (clear, pid))

    for it in items:
        if remaining[it["id"]] > 0:
            plan.eta[it["id"]] = None  # not finished within the horizon (or nothing can print it)
        else:
            plan.eta[it["id"]] = last_end[it["id"]] or None
    return plan
