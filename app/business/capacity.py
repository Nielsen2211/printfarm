"""Capacity calendar: one shared plan for every production run and open order.

Every run and every order works out its date against the same printers, so two runs of 500 pcs
don't both say "done Friday". The plan is played forward with the print queue's own planner
(``app/queue/planner.py``), so it respects:

  * the printers that can print now (offline, paused, in error or on hold are not counted),
    how long the print on each one still runs, and plates waiting to be cleared,
  * the owner's day from the queue settings (a finished plate waits until someone comes by),
    and automatic plate changers,
  * what is already in the print queue, in queue order (that is what the printers will print first),
  * each product's real pace: the median of its last successful plates, else the file's
    estimate, else the product's "minutes per plate",
  * the share of plates that failed before (more plates are planned for them).

What isn't in the queue yet is planned after it, earliest deadline first. ``ask()`` answers
"when can I deliver N pcs?" by putting a new order last (and, for comparison, first).
"""
from __future__ import annotations

import math
import statistics
import time
from datetime import date, datetime, timedelta

from ..queue import planner
from ..queue.schedule import Schedule
from ..settings import Settings

HORIZON_DAYS = 90
DEFAULT_PLATE_S = 2 * 3600
MAX_FAIL = 0.5
QUEUE_PRIO = 1_000_000   # queue items go before production that isn't queued yet
FIRST_PRIO = 2_000_000   # "if it went first"


def day_of(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else None


def verdict(finish: float | None, due: str | None, today: str) -> str:
    """ok | risk (will miss the deadline) | late (the deadline has passed) | none (no deadline) | unknown."""
    if due and due < today:
        return "late"
    if finish is None:
        return "unknown" if not due else "risk"
    if not due:
        return "none"
    return "risk" if day_of(finish) > due else "ok"


def slack_days(finish: float | None, due: str | None) -> int | None:
    if not finish or not due:
        return None
    return (date.fromisoformat(due) - date.fromisoformat(day_of(finish))).days


class Capacity:
    def __init__(self, svc):
        self.svc = svc
        self.db = svc.db

    # ---- inputs ------------------------------------------------------
    @property
    def queue(self):
        return self.svc.queue

    def schedule(self) -> Schedule:
        q = self.queue
        if q is not None:
            return q.schedule
        try:
            return Schedule.from_dict(Settings(self.db).get("queue.schedule") or {})
        except ValueError:
            return Schedule()

    def printers(self, now: float) -> tuple[list[dict], list[dict]]:
        """(printers counted, printers left out with a reason) in the planner's shape."""
        m = self.svc.manager
        if m is None:
            return [], []
        only = set(self.svc.settings().get("capacity_printers") or [])
        used, left = [], []
        for v in m.all_views():
            if only and v["id"] not in only:
                continue
            st = v["state"]["status"]
            p = {"id": v["id"], "name": v["name"], "group": v["group"], "model": v["model"], "kind": v["kind"],
                 "accepts": v["accepts"], "capabilities": v["capabilities"], "state": v["state"],
                 "job_name": v["state"].get("job_name")}
            why = None
            if "print" not in v["capabilities"]:
                why = "Can't start prints"
            elif not v["enabled"] or st == "offline":
                why = "Offline"
            elif st == "error":
                why = "Printer error"
            elif st == "paused":
                why = "Paused"
            elif v.get("hold_reason") and st not in ("printing", "preparing"):
                why = v["hold_reason"]
            if why:
                left.append({"id": v["id"], "name": v["name"], "reason": why})
                continue
            if st in ("printing", "preparing"):
                p.update(plan_state="busy", free_at=now + (v["state"].get("remaining_s") or 0))
            elif v["plate_clear_pending"]:
                p.update(plan_state="plate")
            else:
                p.update(plan_state="free")
            swap = v.get("plate_swap")
            if swap and not (v.get("maintenance") or {}).get("mode"):
                p["plate_swap"] = swap
            used.append(p)
        return used, left

    def plate_seconds(self, p: dict) -> tuple[float, str]:
        """Seconds one plate of product ``p`` takes on a printer, and where that number comes from."""
        rows = self.db.query(
            "SELECT qr.ended_at - qr.started_at AS s FROM queue_runs qr JOIN queue_items qi ON qi.id = qr.item_id "
            "JOIN business_runs br ON qi.tag = 'business_run:' || br.id "
            "WHERE br.product_id = ? AND qr.outcome = 'success' AND qr.ended_at > qr.started_at "
            "ORDER BY qr.ended_at DESC LIMIT 10", (p["id"],)) if self._has_queue_tables() else []
        if len(rows) < 3 and p.get("file_match"):
            from .service import norm_name
            jobs = self.db.query("SELECT name, ended_at - started_at AS s FROM print_jobs WHERE outcome = 'success' "
                                 "AND ended_at > started_at ORDER BY ended_at DESC LIMIT 500")
            rows += [j for j in jobs if norm_name(j["name"]) == p["file_match"]][:10]
        if len(rows) >= 3:
            return float(statistics.median(r["s"] for r in rows)), "measured"
        if p.get("file_id") and self.queue is not None:
            try:
                f = self.queue.library.get(p["file_id"])
                est = self.queue.library.plate_info(f, 1).get("est_time_s") if f else None
                if est:
                    return float(est), "file"
            except Exception:  # noqa: BLE001
                pass
        if p.get("plate_minutes"):
            return float(p["plate_minutes"]) * 60, "product"
        return float(DEFAULT_PLATE_S), "guess"

    def _has_queue_tables(self) -> bool:
        return bool(self.db.one("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'queue_runs'"))

    def fail_share(self, pid: int) -> float:
        r = self.db.one("SELECT COALESCE(SUM(plates_ok),0) AS ok, COALESCE(SUM(plates_failed),0) AS bad "
                        "FROM business_runs WHERE product_id = ?", (pid,))
        total = r["ok"] + r["bad"]
        return min(MAX_FAIL, r["bad"] / total) if total >= 5 else 0.0

    def _fits_for(self, p: dict):
        """A fits(printer, item) test for product ``p``: the queue's own test on the product's file when possible."""
        q = self.queue
        if q is None or not p.get("file_id"):
            return lambda pv: True
        try:
            it = q.preview_item(p["file_id"])
        except Exception:  # noqa: BLE001
            it = None
        if not it:
            return lambda pv: True

        def ok(pv):
            try:
                return q.fits(pv, it, now=False)[0]
            except Exception:  # noqa: BLE001
                return True
        return ok

    # ---- demand ------------------------------------------------------
    def demands(self) -> tuple[list[dict], list[dict]]:
        """(demands, queue items that aren't production) for the planner. A demand is plates of one product."""
        svc = self.svc
        prods = {p["id"]: p for p in self.db.query("SELECT * FROM business_products")}
        runs = svc.runs("open")
        orders = {o["id"]: o for o in svc.orders("active") if o["status"] == "open"}
        out: list[dict] = []
        info: dict[int, tuple] = {}

        def product_info(pid):
            if pid not in info:
                s, src = self.plate_seconds(prods[pid])
                info[pid] = (s, src, self.fail_share(pid), self._fits_for(prods[pid]))
            return info[pid]

        def add(kind, key, pid, units, plates, due, label, **extra):
            s, src, fail, fits = product_info(pid)
            p = prods[pid]
            out.append({"key": key, "kind": kind, "product_id": pid, "product": p["name"], "label": label,
                        "units": units, "plates": plates, "units_per_plate": max(1, p["units_per_plate"]),
                        "plate_s": s, "pace": src, "fail": fail, "fits": fits, "due_date": due, **extra})

        # what the queue holds, in queue order
        queued = self.queue.items("active") if self.queue is not None else []
        others, by_run = [], {}
        for it in queued:
            tag = it.get("tag") or ""
            if tag.startswith("business_run:"):
                by_run.setdefault(int(tag.split(":", 1)[1]), []).append(it)
            elif it["status"] == "queued" or it["runs"]:
                others.append(it)

        # production runs; leftover of runs not tied to an order can cover orders of the same product
        pool: dict[int, list[list]] = {}
        for r in runs:
            if r["status"] == "paused":
                continue  # paused by the owner: not planned until it is started again
            o = orders.get(r["order_id"]) if r["order_id"] else None
            due = r["due_date"] or (o["due_date"] if o else None)
            label = (f"#{o['number']}" if o else "") or r["note"] or ""
            items = by_run.get(r["id"], [])
            in_queue = sum(i["remaining"] for i in items)
            printing = sum(len(i["runs"]) for i in items)
            ends = [time.time() + (x.get("remaining_s") or 0) for i in items for x in i["runs"]]
            extra_plates = max(0, r["plates_left"] - in_queue - printing)
            add("run", f"run:{r['id']}", r["product_id"], r["remaining"], r["plates_left"], due, label,
                run_id=r["id"], order_id=r["order_id"], queue_items=[i["id"] for i in items],
                queue_plates=in_queue, extra_plates=extra_plates, active_ends=ends,
                position=min((i["position"] for i in items), default=None))
            if not r["order_id"]:
                pool.setdefault(r["product_id"], []).append([r["remaining"], f"run:{r['id']}", 0])

        # open orders: what they miss that no run makes yet
        for o in sorted(orders.values(), key=lambda o: (o["due_date"] or "9999", o["created_at"], o["id"])):
            for ln in o["lines"]:
                short = ln["missing"] - ln["in_production"]
                if short <= 0:
                    continue
                for slot in pool.get(ln["product_id"], []):
                    take = min(slot[0], short)
                    if take > 0:
                        slot[0] -= take
                        slot[2] += take
                        short -= take
                        # the order gets its units when the run has made this many (earlier orders first)
                        o.setdefault("_covered_by", []).append((slot[1], slot[2]))
                if short <= 0:
                    continue
                upp = max(1, ln["units_per_plate"])
                add("order", f"order:{o['id']}:{ln['product_id']}", ln["product_id"], short, math.ceil(short / upp),
                    o["due_date"], f"#{o['number']}", order_id=o["id"], queue_plates=0, extra_plates=math.ceil(short / upp),
                    active_ends=[], queue_items=[], position=None)
        self._orders = orders
        return out, others

    # ---- the plan ----------------------------------------------------
    def simulate(self, demands: list[dict], others: list[dict], now: float, printers: list[dict],
                 sched: Schedule, horizon_s: int, first_key: str | None = None) -> tuple[dict, list[dict]]:
        """Play everything forward. Returns ({key: finish ts or None}, assignments)."""
        items, owner = [], {}
        q = self.queue
        n = len(others) + sum(1 for d in demands if d["queue_items"]) + 1
        qorder = sorted([("o", it["priority"], it["position"], it) for it in others]
                        + [("d", 0, d["position"], d) for d in demands if d["queue_items"] and d["position"] is not None],
                        key=lambda x: (-x[1], x[2]))
        rank = 0
        for kind, _prio, _pos, x in qorder:
            rank += 1
            prio = QUEUE_PRIO + (n - rank)
            if kind == "o":
                iid = -x["id"]
                items.append({"id": iid, "name": x["name"], "remaining": x["remaining"], "held": x["held"],
                              "priority": prio, "est_time_s": x.get("est_time_s"),
                              "active_ends": [now + (r.get("remaining_s") or 0) for r in x["runs"]], "_it": x})
                owner[iid] = None
            else:
                iid = len(items) + 1
                items.append({"id": iid, "name": x["product"], "remaining": x["queue_plates"], "held": False,
                              "priority": prio, "est_time_s": x["plate_s"], "active_ends": x["active_ends"], "_d": x})
                owner[iid] = x["key"]
        # not in the queue yet: earliest deadline first, then in the order they were made
        rest = sorted([d for d in demands if d["extra_plates"] > 0 or not d["queue_items"]],
                      key=lambda d: (0 if d["key"] == first_key else 2 if d["kind"] == "new" else 1,
                                     d["due_date"] or "9999", d["key"]))
        for i, d in enumerate(rest):
            plates = d["extra_plates"] if d["queue_items"] else d["plates"]
            plates = math.ceil(plates / (1 - d["fail"])) if plates else 0
            iid = 100_000 + i
            prio = FIRST_PRIO if d["key"] == first_key else len(rest) - i
            items.append({"id": iid, "name": d["product"], "remaining": plates, "held": False, "priority": prio,
                          "est_time_s": d["plate_s"], "active_ends": [] if d["queue_items"] else d["active_ends"], "_d": d})
            owner[iid] = d["key"]

        def fits(pv, it):
            if "_d" in it:
                return it["_d"]["fits"](pv), None
            if q is None:
                return True, None
            try:
                return q.fits(pv, it["_it"], now=False)
            except Exception:  # noqa: BLE001
                return True, None

        plan = planner.simulate(now, printers, items, sched, fits, horizon_s)
        finish: dict[str, float | None] = {}
        for it in items:
            key = owner[it["id"]]
            if key is None:
                continue
            eta = plan.eta.get(it["id"])
            if it["remaining"] == 0 and not it["active_ends"]:
                eta = finish.get(key, now)
            if key in finish and (finish[key] is None or eta is None):
                finish[key] = None
            else:
                finish[key] = max(finish.get(key) or 0, eta) if eta is not None else None
        out = []
        for a in plan.assignments:
            it = next(x for x in items if x["id"] == a["item_id"])
            out.append({**a, "key": owner[a["item_id"]], "product": it["name"],
                        "upp": it["_d"]["units_per_plate"] if "_d" in it else 0})
        return finish, out

    def calendar(self, days: int = 14) -> dict:
        now = time.time()
        today = day_of(now)
        sched = self.schedule()
        printers, left_out = self.printers(now)
        demands, others = self.demands()
        horizon = HORIZON_DAYS * 86400
        finish, assignments = self.simulate(demands, others, now, printers, sched, horizon)
        by_key = {d["key"]: d for d in demands}

        def made_by(key: str, units: int) -> float | None:
            """When run ``key`` has made ``units`` more units (its plates in time order)."""
            d = by_key.get(key)
            if not d or finish.get(key) is None:
                return finish.get(key)
            ends = sorted(d["active_ends"] + [a["end"] for a in assignments if a["key"] == key])
            i = math.ceil(units / d["units_per_plate"]) - 1
            return ends[i] if 0 <= i < len(ends) else finish[key]

        rows = []
        for d in demands:
            f = finish.get(d["key"])
            if not printers:
                f = None
            rows.append({k: v for k, v in d.items() if k not in ("fits", "active_ends", "queue_items", "position")}
                        | {"finish": f, "finish_day": day_of(f), "state": verdict(f, d["due_date"], today),
                           "slack_days": slack_days(f, d["due_date"]), "fail_pct": round(100 * d["fail"], 1)})
        rows.sort(key=lambda r: (r["due_date"] or "9999", r["finish"] or 9e12))

        # orders: ready when every missing item is made
        orders = []
        for o in self._orders.values():
            ends = [finish.get(r["key"]) for r in rows if r.get("order_id") == o["id"]]
            ends += [made_by(k, n) for k, n in o.get("_covered_by", [])]
            if o["state"] == "ready":
                f = now
            elif not printers or any(e is None for e in ends) or not ends:
                f = None
            else:
                f = max(ends)
            orders.append({"id": o["id"], "number": o["number"], "customer": o["customer"] or o["company"],
                           "units": o["units"], "missing_units": o["missing_units"], "due_date": o["due_date"],
                           "finish": f, "finish_day": day_of(f), "state": verdict(f, o["due_date"], today),
                           "slack_days": slack_days(f, o["due_date"]), "ready": o["state"] == "ready"})
        orders.sort(key=lambda o: (o["due_date"] or "9999", o["finish"] or 9e12))

        return {
            "now": now,
            "printers": [{"id": p["id"], "name": p["name"]} for p in printers],
            "left_out": left_out,
            "schedule": sched.to_dict(),
            "demands": rows,
            "orders": orders,
            "days": self._days(assignments, now, days, len(printers), rows, orders),
            "horizon_days": HORIZON_DAYS,
            "plan_days": self._plan_days,
            "at_risk": sum(1 for o in orders if o["state"] in ("risk", "late"))
                       + sum(1 for r in rows if not r.get("order_id") and r["state"] in ("risk", "late")),
        }

    def _days(self, assignments, now, days, n_printers, rows, orders) -> list[dict]:
        start = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
        last = max([a["end"] for a in assignments] + [now])
        self._plan_days = (datetime.fromtimestamp(last) - start).days + 1
        n = max(1, min(HORIZON_DAYS, days))
        labels = {r["key"]: r["label"] for r in rows}
        out = []
        for i in range(n):
            d0 = start + timedelta(days=i)
            t0, t1 = d0.timestamp(), (d0 + timedelta(days=1)).timestamp()
            key = d0.strftime("%Y-%m-%d")
            busy, made = 0.0, {}
            for a in assignments:
                busy += max(0.0, min(a["end"], t1) - max(a["start"], t0, now))
                if t0 <= a["end"] < t1:
                    m = made.setdefault(a["key"] or "", {"key": a["key"], "product": a["product"], "label": labels.get(a["key"], ""),
                                                            "plates": 0, "units": 0})
                    m["plates"] += 1
                    m["units"] += a["upp"]
            avail = n_printers * max(0.0, t1 - max(t0, now))
            due = [{"kind": "order", "id": o["id"], "label": f"#{o['number']}", "state": o["state"]}
                   for o in orders if o["due_date"] == key]
            due += [{"kind": "run", "id": r["run_id"], "label": r["product"], "state": r["state"]}
                    for r in rows if r["kind"] == "run" and not r.get("order_id") and r["due_date"] == key]
            out.append({"day": key, "made": list(made.values()), "plates": sum(m["plates"] for m in made.values()),
                        "units": sum(m["units"] for m in made.values()),
                        "load": round(100 * busy / avail) if avail else 0, "due": due})
        return out

    # ---- "when can I deliver N pcs?" ---------------------------------
    def ask(self, product_id: int, qty: int, by: str | None = None) -> dict:
        p = self.svc.product(product_id)
        now = time.time()
        today = day_of(now)
        sched = self.schedule()
        printers, left_out = self.printers(now)
        demands, others = self.demands()
        free = max(0, p["available"])
        from_stock = min(free, qty)
        need = qty - from_stock
        upp = max(1, p["units_per_plate"])
        s, src, fail, fits = self._product_args(product_id)
        base_finish, _ = self.simulate(demands, others, now, printers, sched, HORIZON_DAYS * 86400)

        def scenario(first: bool):
            if need <= 0:
                return {"finish": now, "finish_day": today, "by_units": qty, "pushed": []}
            new = {"key": "new", "kind": "new", "product_id": product_id, "product": p["name"], "units": need,
                   "plates": math.ceil(need / upp), "extra_plates": math.ceil(need / upp), "units_per_plate": upp,
                   "plate_s": s, "pace": src, "fail": fail, "fits": fits, "due_date": by, "queue_items": [],
                   "queue_plates": 0, "active_ends": [], "position": None, "label": ""}
            finish, assigned = self.simulate(demands + [new], others, now, printers, sched, HORIZON_DAYS * 86400,
                                             first_key="new" if first else "~")
            f = finish.get("new") if printers else None
            by_units = None
            if by:
                end_by = (datetime.fromisoformat(by) + timedelta(days=1)).timestamp()
                by_units = min(qty, from_stock + upp * sum(1 for a in assigned if a["key"] == "new" and a["end"] < end_by))
            pushed = []
            if first:
                for d in demands:
                    before, after = base_finish.get(d["key"]), finish.get(d["key"])
                    if verdict(before, d["due_date"], today) == "ok" and verdict(after, d["due_date"], today) == "risk":
                        pushed.append({"key": d["key"], "label": d["label"] or d["product"], "product": d["product"],
                                       "due_date": d["due_date"], "finish_day": day_of(after)})
            return {"finish": f, "finish_day": day_of(f), "by_units": by_units, "pushed": pushed}

        last = scenario(False)
        first = scenario(True)
        return {
            "product_id": product_id, "product": p["name"], "qty": qty, "from_stock": from_stock, "to_make": need,
            "plates": math.ceil(need / upp) if need > 0 else 0, "plate_s": s, "pace": src, "fail_pct": round(100 * fail, 1),
            "by": by, "printers": len(printers), "left_out": left_out,
            "after_others": last, "first": first,
            "can_make_it": (verdict(last["finish"], by, today) == "ok") if by else None,
            "can_make_it_first": (verdict(first["finish"], by, today) == "ok") if by else None,
        }

    def _product_args(self, pid: int):
        p = self.db.one("SELECT * FROM business_products WHERE id = ?", (pid,))
        s, src = self.plate_seconds(p)
        return s, src, self.fail_share(pid), self._fits_for(p)
