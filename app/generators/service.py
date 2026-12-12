"""Making generator models: one OpenSCAD run at a time, the STL kept until it is saved to the library or the queue."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from ..gridfinity.engine import Engine, OpenScadError
from ..i18n import tr
from . import catalog as C
from . import threemf

log = logging.getLogger(__name__)

KEEP_S = 24 * 3600        # made models nobody saved are deleted after a day
FOLDERS = {"labels": "Labels", "filament": "Filament samples", "calibration": "Calibration"}


class GeneratorService:
    def __init__(self, data_dir: Path, engine: Engine | None = None, settings=None, library=None, queue=None,
                 broadcast=None):
        self.engine = engine or Engine(data_dir, settings.get if settings else None)
        self.work = Path(data_dir) / "generators"
        self.library = library
        self.queue = queue
        self._broadcast = broadcast or (lambda msg: None)
        self.jobs: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    @staticmethod
    def _key(g: C.Generator, p: dict) -> str:
        src = hashlib.sha256(g.path.read_bytes()).hexdigest()[:12]
        raw = json.dumps([g.id, p, src], sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    @staticmethod
    def view(job: dict) -> dict:
        return {k: v for k, v in job.items() if k != "path"}

    def busy(self) -> dict | None:
        return next((j for j in self.jobs.values() if j["state"] == "running"), None)

    def cancel(self, jid: str) -> None:
        """Stop a model being made (the live preview asked for a newer one); OpenSCAD is killed."""
        job = self.jobs.get(jid)
        if job and job["state"] == "running":
            job.update(state="cancelled", seconds=round(time.time() - job["started"], 1))
        task = self._tasks.pop(jid, None)
        if task and not task.done():
            task.cancel()

    def make(self, gid: str, raw: dict, replace: bool = False) -> dict:
        """Start making a model. Raises ParamError for a bad choice, OpenScadError when it can't run.
        ``replace``: stop a model still being made first (the page's live preview changed its mind)."""
        g = C.get(gid)
        if not g:
            raise C.ParamError("Unknown generator.")
        p = g.clean(raw)
        built = g.build(p)
        if not self.engine.find():
            raise OpenScadError(tr("OpenSCAD isn't installed yet"))
        if replace and self.busy():
            self.cancel(self.busy()["id"])
        if self.busy():
            raise OpenScadError(tr("A model is being made. Wait for it to finish."))
        self._tidy()
        key = self._key(g, p)
        path = self.work / f"{key}.stl"
        job = {"id": uuid.uuid4().hex[:12], "generator": g.id, "params": p, "name": built["name"],
               "size_mm": built["size"], "tune": g.tune(p) if g.tune else None, "state": "running", "error": "",
               "started": time.time(), "seconds": 0.0, "bytes": 0, "path": str(path),
               "ext": ".3mf" if built.get("two") else ".stl"}
        if built.get("two"):
            job["file"] = str(path.with_suffix(".3mf"))
        self.jobs[job["id"]] = job
        out = Path(job.get("file") or path)
        if out.exists() and out.stat().st_size > 0 and path.exists():   # made the same model before: no need to wait
            job.update(state="done", bytes=out.stat().st_size)
            path.touch()
            out.touch()
            return self.view(job)
        task = asyncio.create_task(self._run(job, g, built["defines"], path))
        self._tasks[job["id"]] = task
        task.add_done_callback(lambda _t, jid=job["id"]: self._tasks.pop(jid, None))
        return self.view(job)

    async def _run(self, job: dict, g: C.Generator, defines: dict, path: Path):
        self.work.mkdir(parents=True, exist_ok=True)
        # each run has its own working files: a stopped run of the same model may still be cleaning up
        tmp = path.with_name(f"{path.stem}.{job['id']}.part.stl")
        tmp.unlink(missing_ok=True)
        try:
            await self.engine.render(g.path, defines, tmp)
            if job.get("file"):            # two colours: the plate and the letters as two parts of one 3MF
                parts = []
                for part, label in (("base", tr("Plate")), ("text", tr("Letters"))):
                    pf = path.with_name(f"{path.stem}-{part}.{job['id']}.part.stl")
                    await self.engine.render(g.path, {**defines, "part": C.q(part)}, pf)
                    parts.append((label, pf))
                try:
                    await asyncio.to_thread(threemf.write, Path(job["file"]), job["name"][:-4], parts)
                finally:
                    for _, pf in parts:
                        pf.unlink(missing_ok=True)
            tmp.replace(path)
            job.update(state="done", bytes=Path(job.get("file") or path).stat().st_size)
        except asyncio.CancelledError:
            job.update(state="cancelled")
        except OpenScadError as e:
            job.update(state="failed", error=str(e))
        except Exception as e:     # noqa: BLE001 - the page must hear that it ended
            log.exception("generator %s failed", g.id)
            job.update(state="failed", error=tr("OpenSCAD couldn't make the model: {e}", e=str(e) or type(e).__name__))
        finally:
            tmp.unlink(missing_ok=True)
            job["seconds"] = round(time.time() - job["started"], 1)
            self._broadcast({"type": "generators.update", "job": self.view(job)})

    def made_file(self, jid: str) -> Path | None:
        """What is saved and downloaded: the STL, or the 3MF for two colours."""
        p = self.stl(jid)
        if p and self.jobs[jid].get("file"):
            f = Path(self.jobs[jid]["file"])
            return f if f.exists() else None
        return p

    def stl(self, jid: str) -> Path | None:
        job = self.jobs.get(jid)
        if not job or job["state"] != "done":
            return None
        p = Path(job["path"])
        return p if p.exists() else None

    def _tidy(self):
        cutoff = time.time() - KEEP_S
        for jid, j in list(self.jobs.items()):
            if j["state"] != "running" and j["started"] < cutoff:
                del self.jobs[jid]
        if self.work.is_dir():
            for f in [*self.work.glob("*.stl"), *self.work.glob("*.3mf")]:
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass

    def save(self, jid: str, to_queue: bool = False, copies: int = 1, printer_id: int | None = None) -> dict:
        """Put a made model in the library (a folder per kind), and in the queue when asked."""
        if not self.library:
            raise OpenScadError(tr("Turn on the print queue to keep models in the library."))
        src = self.made_file(jid)
        if not src:
            raise OpenScadError(tr("The model is gone. Make it again."))
        job = self.jobs[jid]
        g = C.get(job["generator"])
        tmpdir = Path(tempfile.mkdtemp(dir=self.library.root))
        try:
            tmp = tmpdir / f"model{job.get('ext', '.stl')}"
            shutil.copyfile(src, tmp)
            v = self.library.add(tmp, job["name"], tr(FOLDERS.get(g.group, "Made")))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        if not v.get("duplicate"):
            self.library.add_tags(v["id"], [tr(g.title)])
            fields = {"origin": {"generator": {"id": g.id, "params": job["params"]}, "name": job["name"],
                                 "at": time.time()}}
            if job.get("tune"):
                fields["tower"] = job["tune"]       # read by the slicer (app/generators/tune.py): towers, pauses
            self.library.annotate(v["id"], **fields)
        queued = None
        if to_queue:
            if not self.queue:
                raise OpenScadError(tr("Turn on the print queue to print from here."))
            queued = self.queue.add_item(v["id"], copies=copies, printer_id=printer_id)
        return {"file": {"id": v["id"], "name": v["name"], "duplicate": v.get("duplicate", False)}, "queued": queued}
