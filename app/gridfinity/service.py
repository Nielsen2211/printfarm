"""Making Gridfinity parts: one OpenSCAD run at a time, the STL kept until it is saved to the library or the queue."""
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

from ..i18n import tr
from . import params as P
from .engine import Engine, OpenScadError

log = logging.getLogger(__name__)

KEEP_S = 24 * 3600        # made parts nobody saved are deleted after a day
FOLDER = "Gridfinity"
TAG = "Gridfinity"


class GridfinityService:
    def __init__(self, data_dir: Path, settings, library=None, queue=None, broadcast=None):
        self.engine = Engine(data_dir, settings.get if settings else None)
        self.work = self.engine.root / "made"
        self.library = library
        self.queue = queue
        self._broadcast = broadcast or (lambda msg: None)
        self.jobs: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------ jobs
    @staticmethod
    def _key(kind: str, p: dict) -> str:
        raw = json.dumps([kind, p, P.VENDOR.name], sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def view(self, job: dict) -> dict:
        return {k: v for k, v in job.items() if k not in ("path",)}

    def busy(self) -> dict | None:
        return next((j for j in self.jobs.values() if j["state"] == "running"), None)

    def cancel(self, jid: str) -> None:
        """Stop a part being made (the live preview asked for a newer one); OpenSCAD is killed."""
        job = self.jobs.get(jid)
        if job and job["state"] == "running":
            job.update(state="cancelled", seconds=round(time.time() - job["started"], 1))
        task = self._tasks.pop(jid, None)
        if task and not task.done():
            task.cancel()

    def make(self, kind: str, raw: dict, replace: bool = False) -> dict:
        """Start making a part. Raises ParamError for a bad choice, OpenScadError when it can't run.
        ``replace``: stop a part still being made first (the page's live preview changed its mind)."""
        p = P.clean(kind, raw)
        if not self.engine.find():
            raise OpenScadError(tr("OpenSCAD isn't installed yet"))
        if replace and self.busy():
            self.cancel(self.busy()["id"])
        if self.busy():
            raise OpenScadError(tr("A part is being made. Wait for it to finish."))
        self._tidy()
        key = self._key(kind, p)
        path = self.work / f"{key}.stl"
        job = {"id": uuid.uuid4().hex[:12], "kind": kind, "params": p, "name": P.file_name(kind, p),
               "size_mm": P.size_mm(kind, p), "state": "running", "error": "", "started": time.time(),
               "seconds": 0.0, "bytes": 0, "path": str(path)}
        self.jobs[job["id"]] = job
        if path.exists() and path.stat().st_size > 0:            # made the same part before: no need to wait
            job.update(state="done", bytes=path.stat().st_size)
            path.touch()
            return self.view(job)
        task = asyncio.create_task(self._run(job, path))
        self._tasks[job["id"]] = task
        task.add_done_callback(lambda _t, jid=job["id"]: self._tasks.pop(jid, None))
        return self.view(job)

    async def _run(self, job: dict, path: Path):
        self.work.mkdir(parents=True, exist_ok=True)
        # each run has its own working file: a stopped run of the same part may still be cleaning up
        tmp = path.with_name(f"{path.stem}.{job['id']}.part.stl")
        tmp.unlink(missing_ok=True)
        try:
            await self.engine.render(P.scad_file(job["kind"]), P.defines(job["kind"], job["params"]), tmp)
            tmp.replace(path)
            job.update(state="done", bytes=path.stat().st_size)
        except asyncio.CancelledError:
            job.update(state="cancelled")
        except OpenScadError as e:
            job.update(state="failed", error=str(e))
        except Exception as e:     # noqa: BLE001 - the page must hear that it ended
            log.exception("Gridfinity render failed")
            job.update(state="failed", error=tr("OpenSCAD couldn't make the model: {e}", e=str(e) or type(e).__name__))
        finally:
            tmp.unlink(missing_ok=True)
            job["seconds"] = round(time.time() - job["started"], 1)
            self._broadcast({"type": "gridfinity.update", "job": self.view(job)})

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
            for f in self.work.glob("*.stl"):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------ saving
    def save(self, jid: str, to_queue: bool = False, copies: int = 1, printer_id: int | None = None) -> dict:
        """Put a made part in the library (folder Gridfinity), and in the queue when asked."""
        if not self.library:
            raise OpenScadError(tr("Turn on the print queue to keep parts in the library."))
        src = self.stl(jid)
        if not src:
            raise OpenScadError(tr("The part is gone. Make it again."))
        job = self.jobs[jid]
        tmpdir = Path(tempfile.mkdtemp(dir=self.library.root))
        try:
            tmp = tmpdir / "part.stl"
            shutil.copyfile(src, tmp)
            v = self.library.add(tmp, job["name"], FOLDER)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        if not v.get("duplicate"):
            self.library.add_tags(v["id"], [TAG])
            self.library.annotate(v["id"], origin={"gridfinity": {"kind": job["kind"], "params": job["params"]},
                                                   "name": job["name"], "at": time.time()})
        queued = None
        if to_queue:
            if not self.queue:
                raise OpenScadError(tr("Turn on the print queue to print from here."))
            queued = self.queue.add_item(v["id"], copies=copies, printer_id=printer_id)
        return {"file": {"id": v["id"], "name": v["name"], "duplicate": v.get("duplicate", False)}, "queued": queued}
