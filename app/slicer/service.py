"""Slicing jobs: one at a time, in the background, results go into the library next to the model."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
import tempfile
import time
from pathlib import Path

from ..i18n import tr
from . import profiles as P
from . import engine as E
from . import tuning as T
from ..generators import tune
from .engine import Engine, SlicerError, explain_exit, result_json
from .models import check_place, cube_stl, place_mesh

log = logging.getLogger(__name__)

TIMEOUT_S = 45 * 60          # a Pi 4 can take many minutes for a big model
KEEP_JOBS = 30
SUPPORTS = T.SUPPORTS


def wants_3mf(pv: dict | None, machine: str) -> bool:
    """Bambu printers print sliced .3mf projects; everyone else plain G-code."""
    if pv is not None:
        return pv.get("kind") == "bambu"
    return machine.lower().startswith("bambu lab")


def machine_label(m: dict) -> str:
    """'Bambu Lab P1S 0.4 nozzle' -> '0.4 nozzle' (the printer is chosen above it)."""
    model = m.get("m") or ""
    if model and m["n"].startswith(model) and m["n"][len(model):].strip():
        return m["n"][len(model):].strip()
    return m["n"]


class SliceService:
    def __init__(self, db, manager, library, data_dir: Path, settings):
        self.db, self.manager, self.library, self.settings = db, manager, library, settings
        self.engine = Engine(data_dir, settings.get)
        self.jobs: list[dict] = []
        self._next = 1
        self._queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self.on_change = None           # callback(job) to push live updates

    # ------------------------------------------------------------ lifecycle
    async def start(self):
        self._queue = asyncio.Queue()
        self._task = asyncio.create_task(self._worker())

    async def stop(self):
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    # ------------------------------------------------------------ profiles
    def catalog(self) -> dict:
        inst = self.engine.find()
        return P.load_catalog(inst.profiles if inst else None)

    def remembered(self, pid: int) -> dict:
        return (self.settings.get("slicer.printers", {}) or {}).get(str(pid), {})

    def remember(self, pid: int, choice: dict):
        allp = dict(self.settings.get("slicer.printers", {}) or {})
        allp[str(pid)] = {k: choice[k] for k in ("machine", "process", "filament", "supports", "infill", "walls", "brim",
                                                 "extra", "profile") if k in choice}
        self.settings.set("slicer.printers", allp)

    @staticmethod
    def _bambu_spool(pv: dict) -> str:
        """The product name a Bambu AMS reads from a Bambu spool's RFID tag ("PLA Basic"), else ""."""
        extra = (pv.get("state") or {}).get("extra") or {}
        for a in extra.get("ams") or []:
            if a.get("type"):
                return a.get("name") or ""
        return ""

    def _loaded_type(self, pv: dict) -> str:
        """The filament type in the printer (first AMS slot with something, or the loaded spool)."""
        extra = (pv.get("state") or {}).get("extra") or {}
        for a in extra.get("ams") or []:
            if a.get("type"):
                return a["type"]
        for key in ("filament_type", "filament"):
            if isinstance(extra.get(key), str) and extra[key]:
                return extra[key]
        return ""

    def loaded_spool(self, pid: int) -> dict | None:
        """The spool in the printer (first slot) from Filament, with its maker, product and temperatures."""
        try:
            r = self.db.one(
                "SELECT s.id, s.brand, s.material, s.color_name, s.color_hex, s.filament_id, p.name AS product, "
                "p.extruder_temp, p.bed_temp, v.name AS vendor FROM filament_spools s "
                "LEFT JOIN filament_products p ON p.id = s.filament_id LEFT JOIN filament_vendors v ON v.id = p.vendor_id "
                "WHERE s.printer_id = ? AND s.state = 'loaded' ORDER BY COALESCE(s.slot, 0), s.id LIMIT 1", (pid,))
        except Exception:  # noqa: BLE001 - no filament tables: just no spool
            return None
        if not r:
            return None
        r = dict(r)
        brand = r.get("vendor") or r.get("brand") or ""
        product = r.get("product") or ""
        label = " ".join(x for x in (brand, product or r["material"]) if x)
        return {"id": r["id"], "brand": brand, "product": product, "material": r["material"], "label": label,
                "color_name": r.get("color_name") or "", "color_hex": r.get("color_hex") or "",
                "key": f"p{r['filament_id']}" if r.get("filament_id") else f"{brand}|{product}|{r['material']}".lower(),
                "extruder_temp": r.get("extruder_temp"), "bed_temp": r.get("bed_temp")}

    def spool_choice(self, spool: dict) -> str | None:
        return (self.settings.get("slicer.spools", {}) or {}).get(spool["key"])

    def remember_spool(self, spool: dict, filament: str):
        allm = dict(self.settings.get("slicer.spools", {}) or {})
        allm[spool["key"]] = filament
        self.settings.set("slicer.spools", dict(list(allm.items())[-300:]))

    def options(self, printer_id: int | None = None, machine: str | None = None) -> dict:
        """What the slice dialog offers: printer presets, qualities and filaments, with the best picks."""
        cat = self.catalog()
        names = {m["n"]: i for i, m in enumerate(cat["machines"])}
        pv = self.manager.printer_view(printer_id) if printer_id else None
        mem = self.remembered(printer_id) if printer_id else {}
        candidates: list[int] = []
        if pv:
            candidates = P.match_machines(cat, pv.get("model") or "", pv.get("kind") or "")
        pick = machine or mem.get("machine") or (cat["machines"][candidates[0]]["n"] if candidates else "")
        mi = names.get(pick)
        out = {
            "version": cat.get("version", ""),
            "machines": [{"name": cat["machines"][i]["n"], "label": machine_label(cat["machines"][i])} for i in candidates[:12]],
            "machine": pick if mi is not None else "", "processes": [], "process": "", "levels": {}, "filaments": [], "filament": "",
            "supports": mem.get("supports", "off"), "infill": mem.get("infill"), "walls": mem.get("walls"),
            "brim": mem.get("brim", "auto"), "extra": mem.get("extra") or {}, "profile": mem.get("profile") or "",
            "output": "3mf" if wants_3mf(pv, pick) else "gcode", "matched": bool(candidates), "spool": None,
            "filament_reason": "",
            "printer_model": (pv or {}).get("model") or "",
            "bed": cat["machines"][mi].get("b") if mi is not None else None,
        }
        if mi is None:
            return out
        if pick and all(m["name"] != pick for m in out["machines"]):
            out["machines"].insert(0, {"name": pick, "label": pick})
        procs = P.processes_for(cat, mi)
        out["processes"] = [{"name": p["n"], "label": P.short_name(p["n"]), "layer_height": P.layer_height(p)}
                            for p in procs]
        dp = cat["machines"][mi].get("dp")
        out["levels"] = P.quality_levels(procs, dp)
        want_p = mem.get("process") if mem.get("machine") == pick else None
        out["process"] = next((p["n"] for p in procs if p["n"] == want_p), None) \
            or next((p["n"] for p in procs if p["n"] == dp), None) or (procs[0]["n"] if procs else "")
        fils = P.filaments_for(cat, mi)
        own = [f for f in fils if f["c"] is not None]
        generic = [f for f in fils if f["c"] is None]
        out["filaments"] = [{"name": f["n"], "label": P.short_name(f["n"]), "type": f["t"], "own": f["c"] is not None}
                            for f in own + generic]
        loaded = self._loaded_type(pv) if pv else ""
        spool = self.loaded_spool(printer_id) if printer_id else None
        want_f = mem.get("filament") if mem.get("machine") == pick else None
        if spool:
            # the real spool decides: the preset chosen for it before, else the maker's own preset, else generic
            chosen = self.spool_choice(spool)
            if chosen and any(f["n"] == chosen for f in fils):
                out["filament"], own_preset, why = chosen, True, "spool_chosen"
            else:
                out["filament"], own_preset = P.match_filament(cat, mi, spool["brand"], spool["product"],
                                                               spool["material"])
                why = "spool_maker" if own_preset else "spool_generic"
            spool["maker_preset"] = own_preset and not out["filament"].lower().startswith("generic")
            out["spool"] = spool
        elif want_f and any(f["n"] == want_f for f in fils) and not loaded:
            out["filament"], why = want_f, "last_time"
        elif loaded and pv and self._bambu_spool(pv):
            # a Bambu spool the AMS read by its tag: Bambu's own preset for it
            out["filament"], own_preset = P.match_filament(cat, mi, "Bambu", self._bambu_spool(pv), loaded)
            why = "printer_spool" if own_preset else "printer_type"
        else:
            out["filament"] = P.pick_filament(cat, mi, loaded)
            why = "printer_type" if loaded else "no_spool"
        # why this preset, so the dialog can say it in one plain line
        out["filament_reason"] = why
        out["loaded_type"] = loaded
        return out

    def search_machines(self, q: str, limit: int = 30) -> list[dict]:
        cat = self.catalog()
        words = [w for w in re.split(r"\s+", q.lower().strip()) if w]
        hits = []
        for m in cat["machines"]:
            hay = f"{m['v']} {m['n']}".lower()
            if all(w in hay for w in words):
                hits.append({"name": m["n"], "label": m["n"], "vendor": m["v"]})
            if len(hits) >= limit:
                break
        return hits

    # ------------------------------------------------------------ jobs
    def _view(self, j: dict) -> dict:
        return {k: v for k, v in j.items() if not k.startswith("_")}

    def list_jobs(self) -> list[dict]:
        return [self._view(j) for j in reversed(self.jobs)]

    def job(self, jid: int) -> dict | None:
        return next((self._view(j) for j in self.jobs if j["id"] == jid), None)

    def _changed(self, j: dict):
        if self.on_change:
            with contextlib.suppress(Exception):
                self.on_change(self._view(j))

    def submit(self, file_id: int, machine: str, process: str, filament: str, printer_id: int | None = None,
               supports: str = "off", infill: int | None = None, copies: int = 1, plate: int = 0,
               use_file_settings: bool = False, folder: str | None = None, place: dict | None = None,
               walls: int | None = None, brim: str = "auto", extra: dict | None = None, profile: str = "",
               spool_id: int | None = None, auto_key: str | None = None, remember: bool = True) -> dict:
        f = self.library.get(file_id)
        if not f:
            raise SlicerError(tr("File not found"))
        if f["sliced"] and f["ext"] != ".3mf":
            raise SlicerError(tr("This file is already sliced"))
        if f["ext"] not in (".stl", ".obj", ".step", ".3mf"):
            raise SlicerError(tr("This file can't be sliced"))
        if not self.engine.find():
            raise SlicerError(tr("Install OrcaSlicer first (Settings → Slicer)"))
        if not use_file_settings and not (machine and process and filament):
            raise SlicerError(tr("Choose printer, quality and filament"))
        if supports not in SUPPORTS:
            supports = "off"
        if brim not in T.BRIMS:
            brim = "auto"
        try:
            extra = T.clean_extra(extra)
        except ValueError as e:
            raise SlicerError(str(e)) from None
        pv = self.manager.printer_view(printer_id) if printer_id else None
        spool = self.loaded_spool(printer_id) if printer_id and spool_id else None
        if spool and spool["id"] != spool_id:
            spool = None
        spool_temps = {}
        if spool and not use_file_settings:
            if remember:
                self.remember_spool(spool, filament)
            if filament.lower().startswith("generic"):
                # no maker preset: the generic one with the spool's own temperatures (the owner's own values win)
                if spool.get("extruder_temp"):
                    spool_temps["nozzle_temperature"] = str(spool["extruder_temp"])
                    spool_temps["nozzle_temperature_initial_layer"] = str(spool["extruder_temp"])
                if spool.get("bed_temp") is not None:
                    spool_temps["bed_temperature"] = str(spool["bed_temp"])
        j = {"id": self._next, "file_id": file_id, "file_name": f["name"], "printer_id": printer_id,
             "printer_name": (pv or {}).get("name"), "machine": machine, "process": process, "filament": filament,
             "supports": supports, "infill": infill, "walls": walls, "brim": brim, "extra": extra,
             "profile": profile or "", "spool_temps": spool_temps, "auto_key": auto_key, "copies": max(1, min(int(copies or 1), 50)),
             "plate": max(0, int(plate or 0)), "use_file_settings": bool(use_file_settings),
             "place": check_place(place) if f["ext"] in (".stl", ".obj") else None,
             "output": "3mf" if wants_3mf(pv, machine or (f.get("printer_model") or "")) else "gcode",
             "folder": f["folder"] if folder is None else folder,
             "status": "waiting", "percent": 0, "message": "", "error": "", "result_id": None, "result_ids": [],
             "created_at": time.time(), "started_at": None, "finished_at": None}
        self._next += 1
        self.jobs.append(j)
        del self.jobs[:-KEEP_JOBS]
        if printer_id and not use_file_settings and remember:
            self.remember(printer_id, {"machine": machine, "process": process, "filament": filament,
                                       "supports": supports, "infill": infill, "walls": walls, "brim": brim,
                                       "extra": extra, "profile": profile or ""})
        self._queue.put_nowait(j)
        self._changed(j)
        return self._view(j)

    def cancel(self, jid: int) -> bool:
        for j in self.jobs:
            if j["id"] == jid and j["status"] in ("waiting", "slicing"):
                if j["status"] == "slicing" and j.get("_task"):
                    j["_task"].cancel()
                j.update(status="cancelled", finished_at=time.time())
                self._changed(j)
                return True
        return False

    async def _worker(self):
        while True:
            j = await self._queue.get()
            if j["status"] != "waiting":
                continue
            j.update(status="slicing", started_at=time.time())
            self._changed(j)
            task = asyncio.create_task(self._slice(j))
            j["_task"] = task
            try:
                rid = await task
                j.update(status="done", percent=100, result_id=rid, finished_at=time.time())
            except asyncio.CancelledError:
                if j["status"] != "cancelled":
                    raise
            except SlicerError as e:
                j.update(status="failed", error=str(e), finished_at=time.time())
            except Exception as e:  # noqa: BLE001
                log.exception("slicing failed")
                j.update(status="failed", error=tr("Slicing failed: {e}", e=str(e) or type(e).__name__),
                         finished_at=time.time())
            finally:
                j.pop("_task", None)
            self._changed(j)
            if j["status"] == "done" and self.manager:
                with contextlib.suppress(Exception):
                    self.manager.events.emit("file_sliced", j.get("printer_id") or 0,
                                             {"job_id": j["id"], "file_id": j["result_id"], "name": j["file_name"]})

    def _progress(self, j: dict):
        last = [0.0]

        def cb(percent: int, text: str):
            j["percent"] = max(j["percent"], min(99, percent))
            j["message"] = text[:120]
            now = time.monotonic()
            if now - last[0] > 1:
                last[0] = now
                self._changed(j)
        return cb

    async def _slice(self, j: dict) -> int:
        inst = self.engine.find()
        if not inst:
            raise SlicerError(tr("Install OrcaSlicer first (Settings → Slicer)"))
        f = self.library.get(j["file_id"])
        if not f:
            raise SlicerError(tr("File not found"))
        src = self.library.path(f)
        self.engine.work.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=f"job{j['id']}-", dir=self.engine.work))
        made: list[str] = []
        try:
            stem = re.sub(r"(\.gcode)?\.(3mf|stl|obj|step|stp)$", "", f["filename"], flags=re.I) or "print"
            placed = j.get("place") and j["copies"] == 1
            if placed:
                model = tmp / "model.stl"
                lo, hi = await asyncio.to_thread(place_mesh, src, f["filename"], model, j["place"])
                self._check_fits(j["machine"], lo, hi)
            else:
                model = tmp / f"model{Path(f['filename']).suffix.lower()}"
                shutil.copyfile(src, model)
            out = tmp / "out"
            out.mkdir()
            args = [str(model)]
            if not j["use_file_settings"]:
                overrides = self._overrides(j)
                settings, fils, datadir = self.engine.write_presets(inst, str(j["id"]), j["machine"], j["process"],
                                                                    [j["filament"]], overrides)
                made = settings + fils
                args += ["--datadir", str(datadir), "--load-settings", ";".join(settings),
                         "--load-filaments", ";".join(fils)]
            args += ["--slice", str(j["plate"]), "--outputdir", str(out), "--allow-newer-file", "--mstpp", "3600"]
            if f["ext"] != ".3mf":
                # placed in the plate view: keep it where it is; else let OrcaSlicer place it
                args += ["--arrange", "0" if placed else "1", "--ensure-on-bed"]
                if j["copies"] > 1:
                    args += ["--repetitions", str(j["copies"])]
            if j["output"] == "3mf":
                args += ["--export-3mf", str(out / f"{stem}.gcode.3mf"), "--min-save"]
            code, text = await self.engine.run(inst, args, tmp, TIMEOUT_S, self._progress(j))
            res = result_json(out)
            if code != 0 or (res and res.get("return_code", 0) != 0):
                log.warning("OrcaSlicer exit %s: %s", code, text[-2000:])
                raise SlicerError(explain_exit(code or res.get("return_code", 0), text, res))
            results = self._pick_output(out, stem, j["output"])
            if not results:
                log.warning("OrcaSlicer made no file: %s", text[-2000:])
                raise SlicerError(tr("OrcaSlicer finished but made no file"))
            tower = tune.clean(self.library.meta(f["id"]).get("tower"))
            if tower:                      # a calibration tower: each section gets its own value
                for result in results:
                    try:
                        await asyncio.to_thread(tune.apply, result, tower)
                    except tune.TuneError as e:
                        raise SlicerError(str(e)) from None
            ids = []
            for result in results:
                v = await asyncio.to_thread(self.library.add, result, result.name, j["folder"])
                ids.append(v["id"])
                if v.get("duplicate"):
                    continue
                if not v.get("has_thumb") and f.get("has_thumb"):
                    self.library.copy_thumbnail(f["id"], v["id"])
                self.library.annotate(v["id"], sliced_from={
                    "file_id": f["id"], "name": f["name"], "machine": j["machine"], "process": j["process"],
                    "filament": j["filament"], "supports": j["supports"], "infill": j["infill"], "copies": j["copies"],
                    "walls": j["walls"], "brim": j["brim"], "extra": j["extra"], "orca": inst.version,
                    "settings": " · ".join(x for x in (P.short_name(j["process"]), P.short_name(j["filament"])) if x),
                    "changes": T.summary(j["supports"], j["infill"], j["walls"], j["brim"], j["extra"])})
            if j.get("auto_key"):          # the queue finds this result again for the same printer preset + settings
                for rid in ids:
                    self.library.add_key(rid, j["auto_key"])
            j["result_ids"] = ids
            return ids[0]
        finally:
            self.engine.cleanup_presets(made)
            shutil.rmtree(tmp, ignore_errors=True)

    def _check_fits(self, machine: str, lo: list, hi: list):
        bed = next((m.get("b") for m in self.catalog()["machines"] if m["n"] == machine), None)
        if not bed:
            return
        x0, y0, w, d, h = bed
        tol = 0.5
        if lo[0] < x0 - tol or lo[1] < y0 - tol or hi[0] > x0 + w + tol or hi[1] > y0 + d + tol \
                or (h and hi[2] > h + tol):
            raise SlicerError(tr("The model doesn't fit on the plate. Make it smaller or turn it."))

    @staticmethod
    def _pick_output(out: Path, stem: str, kind: str) -> list[Path]:
        """The files to keep: the sliced .3mf (all plates in one), or one G-code file per plate."""
        if kind == "3mf":
            p = out / f"{stem}.gcode.3mf"
            if p.exists():
                return [p]
        gcodes = sorted(out.glob("plate_*.gcode"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
        if len(gcodes) == 1:
            dest = out / f"{stem}.gcode"
            gcodes[0].rename(dest)
            return [dest]
        named = []
        for g in gcodes:
            num = re.sub(r"\D", "", g.stem)
            dest = out / f"{stem} plate {num}.gcode"
            g.rename(dest)
            named.append(dest)
        return named

    @staticmethod
    def _overrides(j: dict) -> dict:
        extra = {**(j.get("spool_temps") or {}), **(j.get("extra") or {})}
        return T.overrides(j["supports"], j.get("infill"), j.get("walls"), j.get("brim", "auto"), extra)

    # ------------------------------------------------------------ self-test
    async def self_test(self) -> dict:
        """Slice a 20 mm cube for a common printer, to show the slicer really works on this computer."""
        inst = self.engine.find(fresh=True)
        if not inst:
            raise SlicerError(tr("Install OrcaSlicer first (Settings → Slicer)"))
        cat = self.catalog()
        names = [m["n"] for m in cat["machines"]]
        machine = next((n for n in ("Bambu Lab P1S 0.4 nozzle", "Bambu Lab X1 Carbon 0.4 nozzle") if n in names),
                       names[0] if names else "")
        mi = names.index(machine) if machine else None
        if mi is None:
            raise SlicerError(tr("No printer presets found"))
        procs = P.processes_for(cat, mi)
        dp = cat["machines"][mi].get("dp")
        process = dp if any(p["n"] == dp for p in procs) else (procs[0]["n"] if procs else "")
        filament = P.pick_filament(cat, mi, "PLA")
        self.engine.work.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="test-", dir=self.engine.work))
        made: list[str] = []
        started = time.monotonic()
        try:
            (tmp / "cube.stl").write_bytes(cube_stl())
            out = tmp / "out"
            out.mkdir()
            settings, fils, datadir = self.engine.write_presets(inst, "test", machine, process, [filament])
            made = settings + fils
            code, text = await self.engine.run(inst, [str(tmp / "cube.stl"), "--datadir", str(datadir),
                                                      "--load-settings", ";".join(settings),
                                                      "--load-filaments", ";".join(fils), "--slice", "0",
                                                      "--arrange", "1", "--outputdir", str(out)], tmp, 600)
            res = result_json(out)
            gcode = out / "plate_1.gcode"
            if code != 0 or not gcode.exists():
                log.warning("OrcaSlicer self-test failed (%s): %s", code, text[-3000:])
                missing = self.engine.missing_libraries()
                pkgs = sorted({E.LINUX_PACKAGES.get(x, "") for x in missing} - {""})
                return {"ok": False, "error": explain_exit(code, text, res), "missing": missing, "packages": " ".join(pkgs),
                        "output": text[-1500:]}
            lines = sum(1 for _ in open(gcode, "rb"))
            return {"ok": True, "seconds": round(time.monotonic() - started, 1), "gcode_lines": lines,
                    "machine": machine, "version": inst.version}
        finally:
            self.engine.cleanup_presets(made)
            shutil.rmtree(tmp, ignore_errors=True)
