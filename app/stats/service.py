"""Print statistics: success rate, print hours, filament use and cost, why prints fail,
how long finished printers wait for the plate to be cleared, and how much each printer is used."""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timedelta

from ..db import Database
from ..prefs import Prefs
from ..i18n import tr

# Failure categories the user can pick for a failed print (key -> Danish label lives in the UI).
REASONS = ("adhesion", "spaghetti", "clog", "filament", "layer_shift", "warping", "stopped", "power", "other")


def _guess_reason(error: str | None) -> str | None:
    if not error:
        return None
    e = error.lower()
    if "stoppet af bruger" in e or "stopped by user" in e or "cancel" in e:
        return "stopped"
    if "filament" in e or "runout" in e:
        return "filament"
    if "løsnet" in e or "came loose" in e or "adhesion" in e:
        return "adhesion"
    if "nozzle" in e or "dyse" in e or "clog" in e:
        return "clog"
    return None


class StatsService:
    def __init__(self, db: Database, manager, cost_prefs: Prefs):
        self.db = db
        self.manager = manager
        self.costs = cost_prefs  # shares kwh_price, printer_watts, currency with the filament module
        self._waiting: dict[int, int] = {}  # printer id -> job that ended and is waiting for its plate to be cleared

    # ---- events -----------------------------------------------------
    def on_event(self, event: str, pid: int, data: dict):
        if event == "plate_cleared" or (event == "state_changed" and data.get("new") == "idle"
                                        and data.get("old") in ("finished", "failed")):
            self._cleared(pid, guess=True)
        elif event == "job_started":
            self._cleared(pid, guess=False)  # a new print on a full plate: the wait ended at the latest now
        if event != "job_finished" or data.get("job_id") is None:
            return
        rt = getattr(self.manager, "printers", {}).get(pid)
        st = rt.state if rt else None
        if st is not None and st.status.value in ("finished", "failed"):
            self._waiting[pid] = data["job_id"]  # the plate now has to be cleared
        error = st.error if st else None
        progress = st.progress if st else None
        reason = _guess_reason(error) if data.get("outcome") != "success" else None
        self.db.execute(
            "INSERT INTO stats_job_notes (job_id, error, progress, reason) VALUES (?,?,?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET error=excluded.error, progress=excluded.progress, "
            "reason=COALESCE(stats_job_notes.reason, excluded.reason)",
            (data["job_id"], error, progress, reason))

    def _cleared(self, pid: int, guess: bool):
        """The plate of ``pid`` was cleared: remember when, on the print that was waiting for it.
        ``guess``: after a restart we don't know which print waited, so take the printer's last finished one."""
        job_id = self._waiting.pop(pid, None)
        if job_id is None and guess:
            last = self.db.one("SELECT id, ended_at, outcome FROM print_jobs WHERE printer_id = ? "
                               "ORDER BY started_at DESC LIMIT 1", (pid,))
            if last and last["ended_at"] and last["outcome"] in ("success", "failed"):
                job_id = last["id"]
        if job_id is None:
            return
        self.db.execute(
            "INSERT INTO stats_job_notes (job_id, cleared_at) VALUES (?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET cleared_at=COALESCE(stats_job_notes.cleared_at, excluded.cleared_at)",
            (job_id, time.time()))

    def set_note(self, job_id: int, reason: str | None, note: str | None):
        if not self.db.one("SELECT 1 FROM print_jobs WHERE id = ?", (job_id,)):
            raise LookupError(tr("Print not found"))
        if reason is not None and reason != "" and reason not in REASONS:
            raise ValueError(tr("Unknown reason"))
        self.db.execute(
            "INSERT INTO stats_job_notes (job_id, reason, note) VALUES (?,?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET reason=excluded.reason, note=excluded.note",
            (job_id, reason or None, note))

    # ---- queries ----------------------------------------------------
    def jobs(self, since: float, printer_id: int | None = None, outcome: str | None = None, limit: int = 500,
             q: str = "", before: float | None = None, job_id: int | None = None) -> list[dict]:
        """Prints with cost and notes, newest first. outcome "running" = not ended yet; q searches the print name;
        before (a started_at) fetches the next page."""
        where, params = ["j.started_at >= ?"], [since]
        if printer_id is not None:
            where.append("j.printer_id = ?")
            params.append(printer_id)
        if outcome == "running":
            where.append("j.outcome IS NULL")
        elif outcome:
            where.append("j.outcome = ?")
            params.append(outcome)
        if q.strip():
            where.append("(j.name LIKE ? ESCAPE '\\' OR m.filename LIKE ? ESCAPE '\\')")
            like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [like, like]
        if before is not None:
            where.append("j.started_at < ?")
            params.append(before)
        if job_id is not None:
            where.append("j.id = ?")
            params.append(job_id)
        rows = self.db.query(
            f"""SELECT j.*, p.name AS printer_name, n.error, n.progress, n.reason, n.note, n.cleared_at,
                       m.est_time_s, m.filename,
                       (SELECT COALESCE(SUM(grams), 0) FROM filament_usage u WHERE u.job_id = j.id) AS grams,
                       (SELECT COALESCE(SUM(cost), 0) FROM filament_usage u WHERE u.job_id = j.id) AS filament_cost,
                       (SELECT COUNT(*) FROM filament_usage u WHERE u.job_id = j.id) AS usage_rows
                FROM print_jobs j JOIN printers p ON p.id = j.printer_id
                LEFT JOIN stats_job_notes n ON n.job_id = j.id
                LEFT JOIN filament_job_meta m ON m.job_id = j.id
                WHERE {' AND '.join(where)} ORDER BY j.started_at DESC LIMIT ?""", (*params, limit))
        kwh_price, watts = self.costs.get("kwh_price"), self.costs.get("printer_watts")
        now = time.time()
        waiting_now = {pid: job for pid, job in self._waiting.items()
                       if (rt := getattr(self.manager, "printers", {}).get(pid)) and rt.row.get("plate_clear_pending")}
        for r in rows:
            hours = ((r["ended_at"] or now) - r["started_at"]) / 3600
            r["hours"] = round(hours, 3)
            r["kwh"] = round(hours * watts / 1000, 3)
            r["energy_cost"] = round(r["kwh"] * kwh_price, 2)
            r["grams"] = round(r["grams"], 1)
            r["filament_cost"] = round(r["filament_cost"], 2)
            r["cost"] = round(r["filament_cost"] + r["energy_cost"], 2)
            r["usage_known"] = r.pop("usage_rows") > 0
            # how long the finished print sat on the plate before someone (or a plate changer) cleared it
            if r["cleared_at"] and r["ended_at"]:
                r["wait_hours"] = round(max(0.0, r["cleared_at"] - r["ended_at"]) / 3600, 3)
            elif r["ended_at"] and waiting_now.get(r["printer_id"]) == r["id"]:
                r["wait_hours"] = round(max(0.0, now - r["ended_at"]) / 3600, 3)  # still waiting
            else:
                r["wait_hours"] = None
        return rows

    def job(self, job_id: int) -> dict | None:
        rows = self.jobs(0, job_id=job_id, limit=1)
        if not rows:
            return None
        rows[0]["currency"] = self.costs.get("currency")
        return rows[0]

    def summary(self, days: int = 30) -> dict:
        days = max(1, min(int(days), 3650))
        start_day = (datetime.now() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        since = start_day.timestamp()
        jobs = [j for j in self.jobs(since, limit=100000) if j["outcome"]]
        done = [j for j in jobs if j["outcome"] in ("success", "failed")]

        def agg(items):
            s = sum(1 for j in items if j["outcome"] == "success")
            f = sum(1 for j in items if j["outcome"] == "failed")
            c = sum(1 for j in items if j["outcome"] == "cancelled")
            return {
                "jobs": len(items), "success": s, "failed": f, "cancelled": c,
                "success_rate": round(100 * s / (s + f), 1) if s + f else None,
                "hours": round(sum(j["hours"] for j in items), 1),
                "grams": round(sum(j["grams"] for j in items)),
                "filament_cost": round(sum(j["filament_cost"] for j in items), 2),
                "energy_cost": round(sum(j["energy_cost"] for j in items), 2),
                "kwh": round(sum(j["kwh"] for j in items), 1),
                "cost": round(sum(j["cost"] for j in items), 2),
                "waste_grams": round(sum(j["grams"] for j in items if j["outcome"] != "success")),
                "waste_cost": round(sum(j["cost"] for j in items if j["outcome"] != "success"), 2),
                **wait(items),
            }

        def wait(items):
            w = [j["wait_hours"] for j in items if j["wait_hours"] is not None]
            return {"waits": len(w), "wait_hours": round(sum(w), 1),
                    "avg_wait_min": round(60 * sum(w) / len(w)) if w else None}

        totals = agg(jobs)
        totals["avg_cost_success"] = round(sum(j["cost"] for j in done if j["outcome"] == "success") / totals["success"], 2) \
            if totals["success"] else None

        per_day = []
        by_day = defaultdict(list)
        for j in jobs:
            by_day[datetime.fromtimestamp(j["started_at"]).date().isoformat()].append(j)
        for i in range(days):
            d = (start_day + timedelta(days=i)).date().isoformat()
            a = agg(by_day.get(d, []))
            per_day.append({"date": d, "success": a["success"], "failed": a["failed"], "cancelled": a["cancelled"],
                            "hours": a["hours"]})

        per_printer = []
        printers = self.db.list_printers()
        by_printer = defaultdict(list)
        for j in jobs:
            by_printer[j["printer_id"]].append(j)
        now = time.time()
        for p in printers:
            a = agg(by_printer.get(p["id"], []))
            # share of the period the printer printed or stood finished waiting, counted from when it was added
            span = max(3600.0, now - max(since, p.get("created_at") or since)) / 3600
            a.update(printer_id=p["id"], name=p["name"],
                     utilization=round(min(100.0, 100 * a["hours"] / span), 1),
                     waiting=round(min(100.0, 100 * a["wait_hours"] / span), 1))
            per_printer.append(a)
        per_printer.sort(key=lambda a: (-(a["failed"]), a["name"]))

        reasons = defaultdict(int)
        for j in jobs:
            if j["outcome"] == "failed":
                reasons[j["reason"] or "unknown"] += 1

        items = defaultdict(list)
        for j in jobs:
            items[j["name"] or "–"].append(j)
        top = []
        for name, its in items.items():
            a = agg(its)
            ok = [j for j in its if j["outcome"] == "success"]
            top.append({"name": name, "jobs": a["jobs"], "success": a["success"], "failed": a["failed"],
                        "success_rate": a["success_rate"],
                        "avg_hours": round(sum(j["hours"] for j in ok) / len(ok), 2) if ok else None,
                        "avg_grams": round(sum(j["grams"] for j in ok) / len(ok), 1) if ok else None,
                        "avg_cost": round(sum(j["cost"] for j in ok) / len(ok), 2) if ok else None})
        top.sort(key=lambda x: -x["jobs"])

        mats = self.db.query(
            """SELECT u.material, u.color_hex, s.color_name, SUM(u.grams) AS grams, SUM(u.cost) AS cost
               FROM filament_usage u JOIN print_jobs j ON j.id = u.job_id
               LEFT JOIN filament_spools s ON s.id = u.spool_id
               WHERE j.started_at >= ? GROUP BY u.material, u.color_hex ORDER BY grams DESC""", (since,))
        for m in mats:
            m["grams"], m["cost"] = round(m["grams"]), round(m["cost"], 2)

        return {"days": days, "since": since, "currency": self.costs.get("currency"), "totals": totals,
                "per_day": per_day, "per_printer": per_printer,
                "fail_reasons": sorted(({"reason": k, "count": v} for k, v in reasons.items()), key=lambda x: -x["count"]),
                "items": top[:20], "materials": mats}
