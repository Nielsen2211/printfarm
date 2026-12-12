"""Print queue: items waiting to be printed, automatic start on free printers, the plan ahead.

Public Python API (used by other modules, e.g. app/business): ``app.state.queue`` is a QueueService.

    add_item(file_id, copies=1, priority=0, tag=None, printer_id=None, group=None, note="", plate=1) -> item_id
    cancel_by_tag(tag) -> int          items(tag=..., status=...) -> list[dict]       item(id) -> dict
    add_matcher(fn)                    fn(printer_view, item) -> (ok, reason): veto a printer for an item
    set_slicer(obj)                    slices 3D models when a printer gets them (app/slicer/autoslice.py):
                                       obj.can_slice(pv, item) -> (ok, reason)
                                       obj.prepare(pv, item) -> ("ready", file_id) | ("slicing", job_id) | ("failed", why)
                                       obj.job_failed(job_id) -> reason or None

Events on ``manager.events`` (printer_id = the printer that prints):
    queue_item_started  {item_id, run_id, tag, file_id}
    queue_item_finished {item_id, run_id, tag, file_id, outcome}   outcome: success | failed | cancelled
    queue_item_done     {item_id, tag, file_id}                    all copies printed
A failed or cancelled copy goes back into the queue by itself.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from typing import Callable

from ..db import Database
from ..manager import PrinterManager
from ..models import AdapterError
from ..settings import is_enabled
from . import planner
from .library import SLICEABLE, Library
from .compat import runs_on
from .metadata import clean_model
from .schedule import Schedule
from ..i18n import tr

log = logging.getLogger(__name__)

PRIORITIES = {2: "Urgent", 1: "High", 0: "Normal", -1: "Low"}
START_TIMEOUT_S = 6 * 60      # printer must report printing this long after we sent the file
COOLDOWN_S = 5 * 60           # don't retry a printer that refused a job right away
TICK_S = 5.0

Matcher = Callable[[dict, dict], "tuple[bool, str | None]"]


def _hex_rgb(c: str) -> tuple[int, int, int] | None:
    c = (c or "").lstrip("#")
    if len(c) < 6:
        return None
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except ValueError:
        return None


def color_distance(a: str, b: str) -> float:
    x, y = _hex_rgb(a), _hex_rgb(b)
    if not x or not y:
        return 999.0
    return sum((i - j) ** 2 for i, j in zip(x, y)) ** 0.5


def same_type(a: str, b: str) -> bool:
    a, b = (a or "").upper().replace(" ", ""), (b or "").upper().replace(" ", "")
    return bool(a and b) and (a == b or a.startswith(b) or b.startswith(a))


def needs_slicing(it: dict) -> bool:
    """A 3D model, or a .3mf project without G-code: it is sliced for the printer that gets it."""
    ext = (it.get("ext") or "").lower()
    return ext in SLICEABLE or (ext == ".3mf" and not it.get("sliced"))


def ams_mapping(ams: list[dict], filaments: list[dict]) -> list[int] | None:
    """Map each project filament (by slot) to an AMS tray: same type, closest colour.
    Returns Bambu's ams_mapping list (global tray id per project filament, -1 = unused) or None."""
    if not ams or not filaments:
        return None
    slots = [f for f in filaments if f.get("slot")]
    if not slots:
        return None
    mapping = [-1] * max(f["slot"] for f in slots)
    for f in slots:
        cands = [a for a in ams if same_type(a.get("type"), f.get("type"))]
        if not cands:
            return None
        best = min(cands, key=lambda a: color_distance(a.get("color", ""), f.get("color", "")))
        mapping[f["slot"] - 1] = int(best.get("unit", 0)) * 4 + int(best.get("slot", 0))
    return mapping


class QueueService:
    def __init__(self, db: Database, manager: PrinterManager, library: Library):
        self.db = db
        self.manager = manager
        self.library = library
        self.matchers: list[Matcher] = []
        self.slicer = None                    # see set_slicer()
        self._slicing: dict[int, dict] = {}   # printer_id -> {item_id, job_id, since}: sliced for it, starts when ready
        self.log: deque[dict] = deque(maxlen=80)
        self._pending: dict[int, int] = {}    # printer_id -> run_id sent but not yet printing
        self._cooldown: dict[int, float] = {}
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._kick_handle: asyncio.TimerHandle | None = None
        manager.events.subscribe(self._on_event)

    # ---------------------------------------------------------------- lifecycle
    async def start(self):
        self._recover()
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()

    def _recover(self):
        """After a restart: settle runs whose print ended while we were down."""
        for run in self.db.query("SELECT * FROM queue_runs WHERE ended_at IS NULL"):
            job = self.db.one("SELECT * FROM print_jobs WHERE id = ?", (run["print_job_id"],)) if run["print_job_id"] else None
            if job and job["ended_at"] is None:
                continue  # still printing; the manager reports the end as usual
            if job:
                self._finish_run(run, job["outcome"] or "failed")
            else:
                self.db.execute("UPDATE queue_runs SET ended_at = ?, outcome = 'error', error = ? WHERE id = ?",
                                (time.time(), tr("Interrupted when Spoolmill restarted"), run["id"]))

    async def _loop(self):
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self._check_timeouts()
                await self.dispatch()
            except Exception:  # noqa: BLE001
                log.exception("queue tick failed")

    def kick(self, delay: float = 0.3):
        """Dispatch soon (debounced). Safe to call from event handlers."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._kick_handle:
            self._kick_handle.cancel()
        self._kick_handle = loop.call_later(delay, lambda: asyncio.ensure_future(self.dispatch()))

    def changed(self):
        self.manager.broadcast({"type": "queue.update"})

    def note(self, kind: str, text: str, printer_id: int | None = None, item_id: int | None = None):
        self.log.appendleft({"at": time.time(), "kind": kind, "text": text, "printer_id": printer_id, "item_id": item_id})

    # ---------------------------------------------------------------- settings
    def _setting(self, key: str, default):
        r = self.db.one("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(r["value"]) if r else default

    def _set_setting(self, key: str, value):
        self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value)))

    @property
    def auto(self) -> bool:
        return bool(self._setting("queue.auto", True))

    @property
    def schedule(self) -> Schedule:
        try:
            return Schedule.from_dict(self._setting("queue.schedule", {}))
        except ValueError:
            return Schedule()

    @property
    def max_failures(self) -> int:
        return int(self._setting("queue.max_failures", 3))

    def settings(self) -> dict:
        return {"auto": self.auto, "schedule": self.schedule.to_dict(), "max_failures": self.max_failures,
                "printers": {r["printer_id"]: bool(r["auto"]) for r in self.db.query("SELECT * FROM queue_printers")}}

    def update_settings(self, auto: bool | None = None, schedule: dict | None = None, max_failures: int | None = None):
        if schedule is not None:
            self._set_setting("queue.schedule", Schedule.from_dict(schedule).to_dict())
        if auto is not None:
            self._set_setting("queue.auto", bool(auto))
            self.note("info", tr("Auto start is on") if auto else tr("Auto start is paused"))
        if max_failures is not None:
            self._set_setting("queue.max_failures", max(1, int(max_failures)))
        self.changed()
        self.kick()

    def printer_auto(self, pid: int) -> bool:
        r = self.db.one("SELECT auto FROM queue_printers WHERE printer_id = ?", (pid,))
        return bool(r["auto"]) if r else True

    def set_printer_auto(self, pid: int, auto: bool):
        self.db.execute("INSERT INTO queue_printers (printer_id, auto) VALUES (?, ?) "
                        "ON CONFLICT(printer_id) DO UPDATE SET auto = excluded.auto", (pid, int(auto)))
        self.changed()
        self.kick()

    # ---------------------------------------------------------------- items
    def add_matcher(self, fn: Matcher):
        self.matchers.append(fn)

    def set_slicer(self, obj):
        self.slicer = obj

    def add_item(self, file_id: int, copies: int = 1, priority: int = 0, tag: str | None = None,
                 printer_id: int | None = None, group: str | None = None, note: str = "", plate: int = 1,
                 options: dict | None = None, held: bool = False, top: bool = False) -> int:
        f = self.library.get(file_id)
        if not f:
            raise ValueError(tr("The file isn't in the library"))
        if copies < 1 or copies > 10000:
            raise ValueError(tr("Quantity must be between 1 and 10000"))
        if priority not in PRIORITIES:
            raise ValueError(tr("Unknown priority"))
        if f["plates"] and plate not in [p["index"] for p in f["plates"]]:
            raise ValueError(tr("The file has no plate {plate}", plate=plate))
        if printer_id is not None and not self.db.get_printer(printer_id):
            raise ValueError(tr("Printer not found"))
        pos = self.db.one("SELECT MIN(position) AS lo, MAX(position) AS hi FROM queue_items WHERE status = 'queued'")
        position = ((pos["lo"] or 0) - 1) if top else ((pos["hi"] or 0) + 1)
        iid = self.db.execute(
            "INSERT INTO queue_items (file_id, plate, copies, priority, position, held, printer_id, group_name, tag, note,"
            " options, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (file_id, plate, copies, priority, position, int(held), printer_id, (group or None), tag, note or "",
             json.dumps(options or {}), time.time()))
        self.changed()
        self.kick()
        return iid

    def update_item(self, iid: int, **fields):
        it = self.db.one("SELECT * FROM queue_items WHERE id = ?", (iid,))
        if not it or it["status"] == "cancelled":
            raise KeyError(iid)
        cols: dict = {}
        if "copies" in fields and fields["copies"] is not None:
            c = int(fields["copies"])
            if c < 1 or c > 10000:
                raise ValueError(tr("Quantity must be between 1 and 10000"))
            cols["copies"] = c
            done_now = it["done"] >= c
            cols["status"] = "done" if done_now and it["status"] != "cancelled" else "queued"
            cols["finished_at"] = (it["finished_at"] or time.time()) if done_now else None
        if fields.get("priority") is not None:
            if fields["priority"] not in PRIORITIES:
                raise ValueError(tr("Unknown priority"))
            cols["priority"] = fields["priority"]
        if "held" in fields and fields["held"] is not None:
            cols["held"] = int(bool(fields["held"]))
            if not fields["held"]:
                cols["hold_reason"] = None
                cols["fail_streak"] = 0
        for k, col in (("printer_id", "printer_id"), ("group", "group_name")):
            if k in fields:
                cols[col] = fields[k] or None
        if fields.get("note") is not None:
            cols["note"] = fields["note"]
        if fields.get("options") is not None:
            cols["options"] = json.dumps(fields["options"])
        if cols:
            sets = ", ".join(f"{k} = ?" for k in cols)
            self.db.execute(f"UPDATE queue_items SET {sets} WHERE id = ?", (*cols.values(), iid))
        self.changed()
        self.kick()

    def remove_item(self, iid: int) -> bool:
        """Take an item out of the queue. Copies already printing finish normally."""
        it = self.db.one("SELECT * FROM queue_items WHERE id = ?", (iid,))
        if not it:
            return False
        if self.db.one("SELECT 1 AS x FROM queue_runs WHERE item_id = ?", (iid,)):
            self.db.execute("UPDATE queue_items SET status = 'cancelled', finished_at = ? WHERE id = ?", (time.time(), iid))
        else:
            self.db.execute("DELETE FROM queue_items WHERE id = ?", (iid,))
        self.changed()
        return True

    def cancel_by_tag(self, tag: str) -> int:
        ids = [r["id"] for r in self.db.query("SELECT id FROM queue_items WHERE tag = ? AND status = 'queued'", (tag,))]
        for i in ids:
            self.remove_item(i)
        return len(ids)

    def reorder(self, ids: list[int]):
        """Set the queue order: ``ids`` first in this order, others keep their relative order after them."""
        rest = [r["id"] for r in self.db.query(
            "SELECT id FROM queue_items WHERE status = 'queued' ORDER BY position, id") if r["id"] not in ids]
        for n, iid in enumerate(list(ids) + rest):
            self.db.execute("UPDATE queue_items SET position = ? WHERE id = ?", (n, iid))
        self.changed()
        self.kick()

    def clear_done(self) -> int:
        n = self.db.one("SELECT COUNT(*) AS n FROM queue_items WHERE status != 'queued'")["n"]
        self.db.execute("DELETE FROM queue_items WHERE status != 'queued' AND id NOT IN "
                        "(SELECT item_id FROM queue_runs WHERE ended_at IS NULL)")
        self.changed()
        return n

    # ---------------------------------------------------------------- views
    def _active_runs(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = {}
        for r in self.db.query("SELECT * FROM queue_runs WHERE ended_at IS NULL"):
            out.setdefault(r["item_id"], []).append(r)
        return out

    def items(self, status: str = "active", tag: str | None = None, with_eta: bool = False) -> list[dict]:
        where, params = [], []
        if status == "active":
            where.append("(i.status = 'queued' OR i.id IN (SELECT item_id FROM queue_runs WHERE ended_at IS NULL))")
        elif status == "done":
            where.append("i.status = 'done'")
        elif status != "all":
            where.append("i.status = ?")
            params.append(status)
        if tag is not None:
            where.append("i.tag = ?")
            params.append(tag)
        rows = self.db.query(
            "SELECT i.*, p.name AS printer_name FROM queue_items i LEFT JOIN printers p ON p.id = i.printer_id"
            f" {'WHERE ' + ' AND '.join(where) if where else ''}"
            " ORDER BY CASE i.status WHEN 'queued' THEN 0 ELSE 1 END, i.priority DESC, i.position, i.id", params)
        files = {}
        active = self._active_runs()
        out = [self._item_view(r, files, active) for r in rows]
        if with_eta and status == "active":
            plan = self.plan()
            for it in out:
                it["eta"] = plan["eta"].get(it["id"])
        return out

    def item(self, iid: int) -> dict | None:
        r = self.db.one("SELECT i.*, p.name AS printer_name FROM queue_items i LEFT JOIN printers p ON p.id = i.printer_id"
                        " WHERE i.id = ?", (iid,))
        return self._item_view(r, {}, self._active_runs()) if r else None

    def preview_item(self, file_id: int, plate: int = 1) -> dict | None:
        """The item view a new queue item for ``file_id`` would get, without adding it (for fits() in plans)."""
        if not self.library.get(file_id):
            return None
        row = {"id": 0, "file_id": file_id, "plate": plate, "copies": 1, "done": 0, "failed": 0, "fail_streak": 0,
               "priority": 0, "position": 0, "held": 0, "hold_reason": None, "printer_id": None, "printer_name": None,
               "group_name": None, "tag": None, "note": "", "options": "{}", "status": "queued",
               "created_at": time.time(), "finished_at": None}
        return self._item_view(row, {}, {})

    def _item_view(self, r: dict, files: dict, active: dict) -> dict:
        f = files.get(r["file_id"]) or self.library.get(r["file_id"])
        files[r["file_id"]] = f
        plate = self.library.plate_info(f, r["plate"]) if f else {}
        runs = active.get(r["id"], [])
        printing = []
        for run in runs:
            v = self.manager.printer_view(run["printer_id"])
            printing.append({"run_id": run["id"], "printer_id": run["printer_id"], "printer_name": v["name"] if v else "?",
                             "progress": v["state"]["progress"] if v else None,
                             "remaining_s": v["state"]["remaining_s"] if v else None,
                             "status": v["display_status"] if v else None, "started_at": run["started_at"]})
        multi = bool(f and len(f["plates"]) > 1)
        thumb = None
        if f and f["has_thumb"]:
            thumb = f["thumbnail_url"] + (f"?plate={r['plate']}" if multi else "")
        preparing = [{"printer_id": pid, "printer_name": (self.manager.printer_view(pid) or {}).get("name") or "?",
                      "job_id": s["job_id"]} for pid, s in self._slicing.items() if s["item_id"] == r["id"]]
        remaining = max(0, r["copies"] - r["done"] - len(runs) - len(preparing)) if r["status"] == "queued" else 0
        return {
            "id": r["id"], "file_id": r["file_id"], "plate": r["plate"],
            "name": (f["name"] if f else "?") + (f" · plade {r['plate']}" if multi else ""),
            "filename": f["filename"] if f else None, "ext": f["ext"] if f else None,
            "sliced": f["sliced"] if f else False, "printer_model": f["printer_model"] if f else "",
            "est_time_s": plate.get("est_time_s"), "filament_g": plate.get("filament_g"),
            "filaments": plate.get("filaments") or [], "thumbnail_url": thumb,
            "filament_type": "/".join(dict.fromkeys(x["type"] for x in plate.get("filaments") or [] if x.get("type"))),
            "colors": list(dict.fromkeys(x["color"] for x in plate.get("filaments") or [] if x.get("color"))),
            "copies": r["copies"], "done": r["done"], "failed": r["failed"], "printing": len(runs),
            "remaining": remaining, "priority": r["priority"], "position": r["position"],
            "held": bool(r["held"]), "hold_reason": r["hold_reason"],
            "printer_id": r["printer_id"], "printer_name": r.get("printer_name"), "group": r["group_name"],
            "tag": r["tag"], "note": r["note"], "options": json.loads(r["options"] or "{}"),
            "status": r["status"], "created_at": r["created_at"], "finished_at": r["finished_at"],
            "runs": printing, "eta": None, "preparing": preparing,
            "needs_slicing": bool(f) and needs_slicing({"ext": f["ext"], "sliced": f["sliced"]}),
            "has_model": bool(f) and bool(f["sliced"]) and self.library.has_model(f),
        }

    def runs(self, limit: int = 100) -> list[dict]:
        return self.db.query(
            "SELECT r.*, p.name AS printer_name, f.name AS file_name FROM queue_runs r"
            " JOIN printers p ON p.id = r.printer_id JOIN queue_items i ON i.id = r.item_id"
            " JOIN library_files f ON f.id = i.file_id ORDER BY r.started_at DESC LIMIT ?", (limit,))

    # ---------------------------------------------------------------- matching
    def fits(self, pv: dict, it: dict, now: bool = True) -> tuple[bool, str | None]:
        """Can printer ``pv`` (manager.printer_view) print queue item ``it`` (item view)?

        ``now=False`` leaves out what changes by itself or with a spool swap (hold, AMS, matchers):
        a printer that fails then can never print the item as it is."""
        if now and it["held"]:
            return False, tr("On hold")
        if it["printer_id"] is not None and it["printer_id"] != pv["id"]:
            return False, tr("Only for {printer}", printer=it.get('printer_name') or tr("another printer"))
        if it["group"] and it["group"] != pv["group"]:
            return False, tr("Only for the group {group}", group=it['group'])
        if "print" not in pv["capabilities"]:
            return False, tr("The printer can't start prints")
        if self._slices(pv, it):
            ok, why = (False, tr("Slice the file first")) if self.slicer is None else self.slicer.can_slice(pv, it)
            if not ok and not it.get("needs_slicing"):    # a file for another model that could be sliced again
                return False, tr("Sliced for {model}", model=it['printer_model']) + " · " + why
            if not ok:
                return False, why
        elif it["ext"] not in pv["accepts"]:
            return False, tr("The printer doesn't take {ext} files", ext=it['ext'])
        elif it["ext"] == ".3mf" and not it["sliced"] and pv["kind"] != "simulator":
            return False, tr("The file isn't sliced")
        if self._other_model(pv, it) and not self._slices(pv, it):
            if not it.get("has_model"):
                return False, tr("Sliced for {model}. Only G-code in the file, so it can't be sliced again",
                                 model=it['printer_model'])
            if len([f for f in it["filaments"] if f.get("type")]) > 1:
                return False, tr("Sliced for {model}. Files with more filaments aren't sliced again",
                                 model=it['printer_model'])
            return False, tr("Sliced for {model}", model=it['printer_model'])
        if not now:
            return True, None
        ams = (pv["state"].get("extra") or {}).get("ams") or []
        if ams and it["filaments"]:
            for f in it["filaments"]:
                if f.get("type") and not any(same_type(a.get("type"), f["type"]) for a in ams):
                    return False, tr("Missing {type} in the AMS", type=f['type'])
                if opts.get("match_color") and f.get("color") and not any(
                        same_type(a.get("type"), f["type"]) and color_distance(a.get("color", ""), f["color"]) < 60 for a in ams):
                    return False, tr("Missing the colour {color} in the AMS", color=f['color'])
        for m in self.matchers:
            try:
                ok, why = m(pv, it)
            except Exception:  # noqa: BLE001
                log.exception("queue matcher failed")
                continue
            if not ok:
                return False, why
        return True, None

    def blocked(self, it: dict, views: list[dict] | None = None) -> str | None:
        """Why no printer can ever print the item as it is (wrong model, file type, ...), else None.
        Such items are left out of the time the whole queue is done."""
        if it["status"] != "queued" or not it["remaining"]:
            return None
        views = views if views is not None else self.manager.all_views()
        if not views:
            return tr("No printers added")
        reasons = [self.fits(v, it, now=False) for v in views]
        if any(ok for ok, _ in reasons):
            return None
        model = tr("Sliced for {model}", model=it.get("printer_model") or "")
        if all((why or "").startswith(model) and " · " not in why for _, why in reasons):
            return tr("It is sliced for {model}, and none of your printers is one. Slice it again for one of them.",
                      model=it["printer_model"])
        return reasons[0][1]

    def why_waiting(self, it: dict, views: list[dict] | None = None) -> str | None:
        """Short Danish reason why an item is not printing now, for the UI."""
        if it["held"]:
            return it["hold_reason"] or tr("On hold")
        if it.get("preparing") and it["remaining"] == 0:
            return tr("Slicing for {printer}", printer=it["preparing"][0]["printer_name"])
        if it["remaining"] == 0:
            return None
        views = views if views is not None else self.manager.all_views()
        fitting = [v for v in views if self.fits(v, it)[0]]
        if not views:
            return tr("No printers added")
        if not fitting:
            return self.fits(views[0], it)[1] if len(views) == 1 else tr("No printer fits: ") + (
                self.fits(views[0], it)[1] or "")
        if not self.auto:
            return tr("Auto start is paused")
        if not any(self.printer_auto(v["id"]) for v in fitting):
            return tr("Auto start is off on the printers that fit")
        if not any(v["can_start"] for v in fitting):
            holds = [v["hold_reason"] for v in fitting if v.get("hold_reason")]
            if holds and len(holds) == len(fitting):
                return tr(holds[0])
            if any(v["plate_clear_pending"] and v["state"]["status"] in ("finished", "failed") for v in fitting):
                return tr("Waiting for a plate to be cleared")
            return tr("Waiting for a free printer")
        return tr("Waiting for its turn")

    # ---------------------------------------------------------------- dispatch
    def _queued(self) -> list[dict]:
        return [it for it in self.items("active") if it["status"] == "queued"]

    async def dispatch(self) -> list[dict]:
        """Start queued items on every free printer that allows it. Returns the starts made."""
        if not is_enabled(self.db, "queue") or (not self.auto and not self._slicing):
            return []
        async with self._lock:
            started = []
            now = time.time()
            sched = self.schedule
            changed = await self._sliced_ready(started)     # also with auto start off: "Print now" of a model
            if not self.auto:
                if started or changed:
                    self.changed()
                return started
            free = [pv for pv in self.manager.all_views()
                    if pv["can_start"] and pv["id"] not in self._pending and pv["id"] not in self._slicing
                    and self._cooldown.get(pv["id"], 0) <= now and self.printer_auto(pv["id"])]
            items = self._queued() if free else []
            for pv in free:
                it = planner.pick(pv, items, now, sched, self.fits)
                if it is None:
                    continue
                if self._slices(pv, it):
                    if await self._prepare(pv, it):
                        started.append({"printer_id": pv["id"], "item_id": it["id"]})
                    changed = True
                elif await self._start_on(pv, it):
                    started.append({"printer_id": pv["id"], "item_id": it["id"]})
                items = self._queued()  # remaining counts changed
            if started or changed:
                self.changed()
            return started

    # ---------------------------------------------------------------- slicing for a printer
    @staticmethod
    def _other_model(pv: dict, it: dict) -> bool:
        """Is ``it`` sliced for a model whose G-code doesn't run on ``pv`` (app/queue/compat.py)?"""
        return bool(it.get("sliced")) and not (it.get("options") or {}).get("any_model") \
            and not runs_on(clean_model(it.get("printer_model") or ""), clean_model(pv.get("model") or ""))

    @classmethod
    def _slices(cls, pv: dict, it: dict) -> bool:
        """Is ``it`` sliced for ``pv`` before it prints? A 3D model or unsliced project always (the simulator prints
        an unsliced .3mf as it is). A sliced .3mf for another model too, when its 3D model is in it and it uses one
        filament (the printer slices with the spool in it)."""
        if it.get("needs_slicing"):
            return not (it["ext"] == ".3mf" and pv["kind"] == "simulator")
        return bool(it.get("has_model")) and cls._other_model(pv, it) \
            and len([f for f in it.get("filaments") or [] if f.get("type")]) <= 1

    async def _prepare(self, pv: dict, it: dict, raise_errors: bool = False) -> bool:
        """A 3D model picked for ``pv``: print the sliced file kept from before, or slice it now and keep the printer
        for it (``_slicing``) until the slice is done. Returns True when the print started."""
        pid = pv["id"]
        try:
            status, val = self.slicer.prepare(pv, it)
        except Exception as e:  # noqa: BLE001
            log.exception("slicing for the queue failed")
            status, val = "failed", str(e) or type(e).__name__
        if status == "ready":
            return await self._start_on(pv, it, raise_errors=raise_errors, file_id=val)
        if status == "slicing":
            # manual: "Print now" on a held item that only exists for this print; it starts even though held
            self._slicing[pid] = {"item_id": it["id"], "job_id": val, "since": time.time(), "manual": raise_errors}
            self.note("info", tr("Slicing {name} for {printer}", name=it["name"], printer=pv["name"]), pid, it["id"])
            return False
        self._hold(it["id"], tr("Slicing failed: {e}", e=val))
        self.note("error", tr("{name} couldn't be sliced for {printer}: {e}", name=it["name"], printer=pv["name"], e=val),
                  pid, it["id"])
        if raise_errors:
            raise AdapterError(str(val))
        return False

    def _hold(self, iid: int, reason: str):
        self.db.execute("UPDATE queue_items SET held = 1, hold_reason = ? WHERE id = ?", (reason, iid))

    async def _sliced_ready(self, started: list) -> bool:
        """Printers waiting on a slice: start the print when it is done, let the printer go when it failed
        or the printer can't start any more. Returns True when anything changed."""
        changed = False
        for pid, wait in list(self._slicing.items()):
            it = self.item(wait["item_id"])
            pv = self.manager.printer_view(pid)
            if not it or it["status"] != "queued" or (it["held"] and not wait.get("manual")) or not pv:
                self._slicing.pop(pid, None)
                changed = True
                continue
            why = self.slicer.job_failed(wait["job_id"]) if self.slicer else tr("Slice the file first")
            if why:
                self._slicing.pop(pid, None)
                self._hold(it["id"], tr("Slicing failed: {e}", e=why))
                self.note("error", tr("{name} couldn't be sliced for {printer}: {e}", name=it["name"], printer=pv["name"],
                                      e=why), pid, it["id"])
                changed = True
                continue
            if not pv["can_start"] or pid in self._pending:
                self._slicing.pop(pid, None)          # the printer is busy after all; the slice is kept for later
                changed = True
                continue
            status, val = self.slicer.prepare(pv, it)
            if status == "slicing":
                wait["job_id"] = val
                continue
            self._slicing.pop(pid, None)
            changed = True
            it = self.item(wait["item_id"])
            if status == "ready" and await self._start_on(pv, it, file_id=val):
                started.append({"printer_id": pid, "item_id": it["id"]})
            elif status == "failed":
                self._hold(it["id"], tr("Slicing failed: {e}", e=val))
        return changed

    async def start_now(self, iid: int, pid: int) -> str:
        """Start one copy of an item on a given printer right away (manual 'Print nu').
        Returns "started", or "slicing" for a 3D model that is sliced first (it starts by itself when ready)."""
        it = self.item(iid)
        pv = self.manager.printer_view(pid)
        if not it or not pv:
            raise ValueError("Findes ikke")
        if it["remaining"] < 1:
            raise ValueError(tr("All copies have already started"))
        ok, why = self.manager.can_start(pid)
        if not ok:
            raise AdapterError(why)
        ok, why = self.fits(pv, {**it, "held": False, "printer_id": None, "group": None})
        if not ok:
            raise AdapterError(why)
        async with self._lock:
            if pid in self._pending or pid in self._slicing:
                raise AdapterError(tr("The printer is starting another print"))
            if self._slices(pv, it):
                started = await self._prepare(pv, it, raise_errors=True)
                self.changed()
                return "started" if started else "slicing"
            if not await self._start_on(pv, it, raise_errors=True):
                raise AdapterError(tr("The print couldn't be started"))
        self.changed()
        return "started"

    async def _start_on(self, pv: dict, it: dict, raise_errors: bool = False, file_id: int | None = None) -> bool:
        """Send one copy of ``it`` to ``pv``. ``file_id``: print this file instead (the model sliced for the printer)."""
        pid = pv["id"]
        f = self.library.get(file_id or it["file_id"])
        path = self.library.path(f) if f else None
        if not path or not path.exists():
            self.db.execute("UPDATE queue_items SET held = 1, hold_reason = ? WHERE id = ?",
                            (tr("The file is missing on disk"), it["id"]))
            self.note("error", tr("{name}: the file is missing on disk", name=it['name']), pid, it["id"])
            return False
        filaments = it["filaments"]
        opts = {"plate": it["plate"], **(it.get("options") or {})}
        if file_id:                       # the sliced file has its own plate (1) and its own times and filaments
            plate = self.library.plate_info(f, 1)
            opts["plate"] = 1
            filaments = plate.get("filaments") or []
            if plate.get("est_time_s"):
                opts.setdefault("duration_s", plate["est_time_s"])
        if it.get("est_time_s"):
            opts.setdefault("duration_s", it["est_time_s"])  # used by the simulator
        ams = (pv["state"].get("extra") or {}).get("ams") or []
        mapping = ams_mapping(ams, filaments)
        if mapping and "ams_mapping" not in opts:
            opts["ams_mapping"] = mapping
        run_id = self.db.execute("INSERT INTO queue_runs (item_id, printer_id, started_at) VALUES (?,?,?)",
                                 (it["id"], pid, time.time()))
        self._pending[pid] = run_id
        try:
            await self.manager.start_print(pid, path, f["filename"], opts)
        except Exception as e:  # noqa: BLE001
            self._pending.pop(pid, None)
            msg = str(e) or e.__class__.__name__
            self.db.execute("UPDATE queue_runs SET ended_at = ?, outcome = 'error', error = ? WHERE id = ?",
                            (time.time(), msg, run_id))
            self._cooldown[pid] = time.time() + COOLDOWN_S
            self.note("error", tr("Couldn't start {name} on {printer}: {msg}", name=it['name'], printer=pv['name'], msg=msg), pid, it["id"])
            log.warning("queue start failed on %s: %s", pid, msg)
            if raise_errors:
                raise AdapterError(msg) from e
            return False
        self.note("start", tr("{name} started on {printer}", name=it['name'], printer=pv['name']), pid, it["id"])
        # Fast printers (simulator) already reported job_started inside start_print.
        return True

    def _check_timeouts(self):
        now = time.time()
        for pid, run_id in list(self._pending.items()):
            run = self.db.one("SELECT * FROM queue_runs WHERE id = ?", (run_id,))
            if not run or run["ended_at"] is not None:
                self._pending.pop(pid, None)
                continue
            if now - run["started_at"] > START_TIMEOUT_S:
                self._pending.pop(pid, None)
                self.db.execute("UPDATE queue_runs SET ended_at = ?, outcome = 'error', error = ? WHERE id = ?",
                                (now, tr("The printer didn't start printing"), run_id))
                self._cooldown[pid] = now + COOLDOWN_S
                pv = self.manager.printer_view(pid)
                self.note("error", tr("{printer} didn't start printing. Trying again shortly.", printer=pv['name'] if pv else tr("The printer")), pid, run["item_id"])
                self.changed()

    # ---------------------------------------------------------------- printer events
    def _on_event(self, event: str, pid: int, data: dict):
        if event == "job_started":
            run_id = self._pending.pop(pid, None)
            if run_id is None:
                return
            self.db.execute("UPDATE queue_runs SET print_job_id = ? WHERE id = ?", (data.get("job_id"), run_id))
            run = self.db.one("SELECT r.*, i.tag, i.file_id FROM queue_runs r JOIN queue_items i ON i.id = r.item_id WHERE r.id = ?", (run_id,))
            self.manager.events.emit("queue_item_started", pid, {"item_id": run["item_id"], "run_id": run_id,
                                                                  "tag": run["tag"], "file_id": run["file_id"]})
            self.changed()
        elif event == "job_finished":
            run = self.db.one("SELECT * FROM queue_runs WHERE printer_id = ? AND ended_at IS NULL "
                              "ORDER BY started_at DESC LIMIT 1", (pid,))
            if run and (run["print_job_id"] in (None, data.get("job_id"))):
                self._pending.pop(pid, None)
                self._finish_run(run, data.get("outcome") or "failed")
                self.changed()
        elif event in ("plate_cleared", "printer_added", "file_sliced"):
            self.kick()
        elif event == "state_changed" and data.get("new") in ("idle", "finished", "failed"):
            self.kick(1.0)

    def _finish_run(self, run: dict, outcome: str):
        now = time.time()
        self.db.execute("UPDATE queue_runs SET ended_at = ?, outcome = ? WHERE id = ?", (now, outcome, run["id"]))
        it = self.db.one("SELECT * FROM queue_items WHERE id = ?", (run["item_id"],))
        if not it:
            return
        pid = run["printer_id"]
        name = (self.library.get(it["file_id"]) or {}).get("name", "?")
        held_now = False
        if outcome == "success":
            done = it["done"] + 1
            finished = done >= it["copies"]
            self.db.execute("UPDATE queue_items SET done = ?, fail_streak = 0, status = ?, finished_at = ? WHERE id = ?",
                            (done, "done" if finished and it["status"] == "queued" else it["status"],
                             now if finished else None, it["id"]))
            self.library.mark_printed(it["file_id"])
            self.note("done", tr("{name} done ({done}/{copies})", name=name, done=done, copies=it['copies']), pid, it["id"])
        else:
            streak = it["fail_streak"] + (1 if outcome == "failed" else 0)
            hold = outcome == "failed" and streak >= self.max_failures and it["status"] == "queued"
            self.db.execute("UPDATE queue_items SET failed = failed + 1, fail_streak = ?, held = ?, hold_reason = ? WHERE id = ?",
                            (streak, int(hold or it["held"]),
                             tr("Failed {n} times in a row. Check the file and the printer, and release it from hold again.", n=streak) if hold else it["hold_reason"],
                             it["id"]))
            held_now = hold and not it["held"]
            what = tr("failed") if outcome == "failed" else tr("was stopped")
            self.note("failed", tr("{name} {what}. The copy was put back in the queue.", name=name, what=what) + (" " + tr("Put on hold after repeated failures.") if hold else ""),
                      pid, it["id"])
        self.manager.events.emit("queue_item_finished", pid, {"item_id": it["id"], "run_id": run["id"], "tag": it["tag"],
                                                              "file_id": it["file_id"], "outcome": outcome})
        if outcome == "success" and it["done"] + 1 >= it["copies"]:
            self.manager.events.emit("queue_item_done", pid, {"item_id": it["id"], "tag": it["tag"], "file_id": it["file_id"]})
        if held_now:
            self.manager.events.emit("queue_item_held", pid, {"item_id": it["id"], "tag": it["tag"], "name": name, "failures": streak})
        if outcome == "success" and not any(q["remaining"] > 0 and not q["held"] or q["printing"] or q["preparing"]
                                            for q in self._queued()):
            self.manager.events.emit("queue_empty", 0, {"item_id": it["id"], "tag": it["tag"], "name": name})

    # ---------------------------------------------------------------- plan
    def upcoming(self, hours: int = 24, limit: int = 5) -> dict:
        """What the queue will do next, for the dashboard and printer cards: the next job per printer
        and the first few starts overall. Built on ``plan``, so it agrees with the plan page."""
        plan = self.plan(hours)
        items = {it["id"]: it for it in self.items("active")}
        queued = [it for it in items.values() if it["status"] == "queued" and it["remaining"] > 0]
        waiting = [it for it in queued if not it["held"]]

        def job(a: dict, pid: int | None = None) -> dict:
            it = items.get(a["item_id"]) or {}
            return {"item_id": a["item_id"], "name": a["name"], "start": a["start"], "end": a["end"],
                    "estimated": a["estimated"], "printer_id": pid, "thumbnail_url": it.get("thumbnail_url"),
                    "colors": it.get("colors") or [], "filament_type": it.get("filament_type") or ""}

        printers = {}
        starts = []
        for row in plan["timeline"]:
            pid = row["printer_id"]
            first = row["jobs"][0] if row["jobs"] else None
            if first:
                printers[pid] = {"next": job(first, pid), "reason": None, "auto": self.printer_auto(pid)}
                starts.extend(job(a, pid) | {"printer": row["printer"]} for a in row["jobs"][:limit])
            else:
                reason = None
                if waiting:
                    reason = row["reason"] or ("Nothing in the queue fits the printer" if row["state"] != "off" else None)
                printers[pid] = {"next": None, "reason": reason, "auto": self.printer_auto(pid)}
        starts.sort(key=lambda a: a["start"])
        return {
            "now": plan["now"], "auto": self.auto, "mode": plan["mode"], "next_round": plan["next_round"],
            "counts": {"items": len(queued), "copies_left": sum(it["remaining"] for it in queued),
                       "held": sum(1 for it in queued if it["held"]),
                       "printing": sum(it["printing"] for it in items.values())},
            "starts": starts[:limit],
            "printers": printers,
        }

    def plan(self, hours: int = 48) -> dict:
        now = time.time()
        sched = self.schedule
        views = self.manager.all_views()
        active = self._active_runs()
        run_by_printer = {r["printer_id"]: r for runs in active.values() for r in runs}
        printers = []
        for v in views:
            p = {"id": v["id"], "name": v["name"], "group": v["group"], "model": v["model"], "kind": v["kind"],
                 "accepts": v["accepts"], "capabilities": v["capabilities"], "state": v["state"],
                 "job_name": v["state"].get("job_name"), "item_id": (run_by_printer.get(v["id"]) or {}).get("item_id")}
            st = v["state"]["status"]
            if not v["enabled"] or st == "offline":
                p.update(plan_state="off", plan_reason="Offline")
            elif st == "error":
                p.update(plan_state="off", plan_reason="Printer error")
            elif st == "paused":
                p.update(plan_state="off", plan_reason="Paused")
            elif st in ("printing", "preparing"):
                p.update(plan_state="busy", free_at=now + (v["state"].get("remaining_s") or 0))
            elif v["plate_clear_pending"]:
                p.update(plan_state="plate")
            elif v.get("hold_reason"):
                p.update(plan_state="off", plan_reason=v["hold_reason"])
            elif not self.printer_auto(v["id"]) or not self.auto:
                p.update(plan_state="off", plan_reason="Auto start turned off")
            else:
                p.update(plan_state="free")
            if p["plan_state"] in ("busy", "plate") and (not self.printer_auto(v["id"]) or not self.auto):
                p["no_restart"] = True
            swap = v.get("plate_swap")
            if swap and not (v.get("maintenance") or {}).get("mode"):
                p["plate_swap"] = swap  # plates are changed by a machine: plan without waiting for a person
            if v.get("hold_reason") and p["plan_state"] in ("busy", "plate"):
                p["no_restart"] = True
            printers.append(p)
        # printers that must not get new jobs still have plates to clear: plan the clear, then stop
        items = self._queued()
        for it in items:
            it["active_ends"] = [now + (r["remaining_s"] or 0) for r in it["runs"]]
        fits = lambda pv, it: (False, None) if pv.get("no_restart") else self.fits(pv, it)  # noqa: E731
        plan = planner.simulate(now, printers, items, sched, fits, hours * 3600)
        names = {p["id"]: p for p in printers}
        item_by_id = {it["id"]: it for it in items}

        # Group the plate changes: in rounds mode by round, otherwise by the hour they happen.
        rounds: dict[float, dict] = {}
        for c in plan.clears:
            if c.get("auto"):
                continue  # a plate changer does it: nothing for a person to clear
            key = c["at"]
            if sched.mode != "rounds":
                key = max(now, c["at"])
            r = rounds.setdefault(key, {"at": key, "plates": [], "starts": [], "filament": {}})
            p = names[c["printer_id"]]
            r["plates"].append({"printer_id": p["id"], "printer": p["name"], "group": p["group"], "job": c["name"],
                                "finished_at": c["finished_at"], "waits_s": max(0, c["at"] - c["finished_at"])})
        # Paused printers (e.g. out of filament) and printers with an error need a person too:
        # put them in the next visit, so "Next time you come by" doesn't forget them.
        visit = sched.next_available(now)
        if sched.mode != "rounds":
            visit = max(now, visit)
        for p in printers:
            st = p["state"]["status"]
            if p["plan_state"] == "off" and st in ("paused", "error"):
                r = rounds.setdefault(visit, {"at": visit, "plates": [], "starts": [], "filament": {}})
                r.setdefault("attention", []).append({"printer_id": p["id"], "printer": p["name"], "group": p["group"],
                                                      "status": st, "job": p["job_name"] or "",
                                                      "reason": p["state"].get("error") or ""})
        for a in plan.assignments:
            key = a["start"]
            if key not in rounds:
                rounds[key] = {"at": key, "plates": [], "starts": [], "filament": {}}
            r = rounds[key]
            it = item_by_id[a["item_id"]]
            p = names[a["printer_id"]]
            r["starts"].append({"printer_id": p["id"], "printer": p["name"], "item_id": it["id"], "name": it["name"],
                                "end": a["end"], "estimated": a["estimated"]})
            for f in it["filaments"] or [{"type": "", "color": "", "grams": it.get("filament_g")}]:
                k = f"{f.get('type') or '?'}|{f.get('color') or ''}"
                e = r["filament"].setdefault(k, {"type": f.get("type") or "", "color": f.get("color") or "", "grams": 0.0})
                e["grams"] += f.get("grams") or 0
        out_rounds = []
        for r in sorted(rounds.values(), key=lambda r: r["at"]):
            r["filament"] = sorted(r["filament"].values(), key=lambda e: -e["grams"])
            r.setdefault("attention", [])
            out_rounds.append(r)
        if sched.mode == "rounds":
            upcoming = sched.round_times(now, now + hours * 3600)
            have = {r["at"] for r in out_rounds}
            for t in upcoming:
                if t not in have:
                    out_rounds.append({"at": t, "plates": [], "starts": [], "filament": [], "attention": []})
            out_rounds.sort(key=lambda r: r["at"])

        waits = [c["at"] - c["finished_at"] for c in plan.clears if not c.get("current") and not c.get("auto")]
        return {
            "now": now, "hours": hours, "mode": sched.mode,
            "next_round": sched.next_round(now) if sched.mode == "rounds" else None,
            "rounds": out_rounds,
            "timeline": [{"printer_id": p["id"], "printer": p["name"], "group": p["group"], "state": p["plan_state"],
                          "reason": p.get("plan_reason"),
                          "current": ({"name": p["job_name"], "end": p["free_at"]} if p["plan_state"] == "busy" else None),
                          "jobs": [{"item_id": a["item_id"], "name": a["name"], "start": a["start"], "end": a["end"],
                                    "estimated": a["estimated"]} for a in plan.assignments if a["printer_id"] == p["id"]],
                          "clears": [{"at": c["at"], "finished_at": c["finished_at"], "auto": bool(c.get("auto"))} for c in plan.clears if c["printer_id"] == p["id"]]}
                         for p in printers],
            "eta": plan.eta,
            "avg_wait_s": (sum(waits) / len(waits)) if waits else 0,
        }
