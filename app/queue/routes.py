"""REST API for the file library (/api/library) and the print queue (/api/queue)."""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..models import AdapterError
from .library import Library
from .service import PRIORITIES, QueueService
from ..i18n import tr


class ItemIn(BaseModel):
    file_id: int
    plate: int = Field(1, ge=0)          # 0 = one item per plate of the file
    copies: int = Field(1, ge=1, le=10000)
    priority: int = 0
    printer_id: int | None = None
    group: str | None = None
    tag: str | None = None
    note: str = ""
    options: dict = {}
    held: bool = False
    top: bool = False


class ItemPatch(BaseModel):
    copies: int | None = Field(None, ge=1, le=10000)
    priority: int | None = None
    printer_id: int | None = None
    group: str | None = None
    note: str | None = None
    held: bool | None = None
    options: dict | None = None


class OrderIn(BaseModel):
    ids: list[int]


class StartIn(BaseModel):
    printer_id: int


class SettingsIn(BaseModel):
    auto: bool | None = None
    schedule: dict | None = None
    max_failures: int | None = Field(None, ge=1, le=20)


class PrinterPrefIn(BaseModel):
    auto: bool


class FilePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    folder: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=2000)
    tags: list[str] | None = Field(None, max_length=30)


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    action: str                      # move | add_tags | remove_tags | delete
    folder: str | None = Field(None, max_length=200)
    tags: list[str] = Field([], max_length=30)
    force: bool = False              # delete: also files waiting in the queue (their queue jobs go too)


class FolderRenameIn(BaseModel):
    old: str = Field(min_length=1, max_length=200)
    new: str = Field(max_length=200)


def create_router(app: FastAPI, data_dir: Path) -> APIRouter:
    db, manager = app.state.db, app.state.manager
    library = Library(db, Path(data_dir) / "library")
    queue = QueueService(db, manager, library)
    app.state.library = library
    app.state.queue = queue

    @asynccontextmanager
    async def lifespan(_app):
        await queue.start()
        yield
        await queue.stop()

    r = APIRouter(lifespan=lifespan)

    def nf(what=tr("Not found")):
        raise HTTPException(404, what)

    # ---------------------------------------------------------------- library
    def filters(folder, sub, tag, type_, color, model, ext, sliced, printed, time_):
        return dict(folder=folder, sub=sub, tags=tag or [], types=type_ or [], color=color, model=model, ext=ext,
                    sliced=sliced, printed=printed, time=time_)

    @r.get("/api/library/files")
    def list_files(q: str = "", folder: str | None = None, sub: bool = True, tag: list[str] = Query(None),
                   type: list[str] = Query(None), color: str = "", model: str = "", ext: str = "",  # noqa: A002
                   sliced: bool | None = None, printed: str = "", time: str = "", sort: str = ""):
        """Every matching file as a list (no paging). The library page uses /api/library/search."""
        return library.search(q.strip(), **filters(folder, sub, tag, type, color, model, ext, sliced, printed, time),
                              sort=sort, limit=None)["items"]

    @r.get("/api/library/search")
    def search_files(q: str = "", folder: str | None = None, sub: bool = True, tag: list[str] = Query(None),
                     type: list[str] = Query(None), color: str = "", model: str = "", ext: str = "",  # noqa: A002
                     sliced: bool | None = None, printed: str = "", time: str = "", sort: str = "",
                     offset: int = Query(0, ge=0), limit: int = Query(60, ge=1, le=500)):
        return library.search(q.strip(), **filters(folder, sub, tag, type, color, model, ext, sliced, printed, time),
                              sort=sort, offset=offset, limit=limit)

    @r.get("/api/library/ids")
    def search_ids(q: str = "", folder: str | None = None, sub: bool = True, tag: list[str] = Query(None),
                   type: list[str] = Query(None), color: str = "", model: str = "", ext: str = "",  # noqa: A002
                   sliced: bool | None = None, printed: str = "", time: str = ""):
        """The ids of every match, for "select all" (same filters as /api/library/search)."""
        return library.search(q.strip(), **filters(folder, sub, tag, type, color, model, ext, sliced, printed, time),
                              ids_only=True)

    @r.get("/api/library/facets")
    def facets():
        return library.facets()

    @r.get("/api/library/folders")
    def folders():
        return library.folders()

    @r.post("/api/library/folders/rename")
    def rename_folder(p: FolderRenameIn):
        n = library.rename_folder(p.old, p.new)
        if n:
            queue.changed()
        return {"moved": n}

    @r.post("/api/library/bulk")
    def bulk(p: BulkIn):
        if p.action not in ("move", "add_tags", "remove_tags", "delete"):
            raise HTTPException(400, tr("Unknown action"))
        if p.action == "move" and p.folder is None:
            raise HTTPException(400, tr("Choose a folder"))
        if p.action in ("add_tags", "remove_tags") and not p.tags:
            raise HTTPException(400, tr("Write at least one tag"))
        active = queue.items("active") if p.action == "delete" else []
        done, skipped = 0, []
        for fid in dict.fromkeys(p.ids):
            f = library.get(fid)
            if not f:
                continue
            if p.action == "move":
                library.update(fid, folder=p.folder)
            elif p.action == "add_tags":
                library.add_tags(fid, p.tags)
            elif p.action == "remove_tags":
                library.remove_tags(fid, p.tags)
            else:
                busy = [i for i in active if i["file_id"] == fid]
                if any(i["printing"] for i in busy):
                    skipped.append({"id": fid, "name": f["name"], "reason": tr("The file is being printed right now")})
                    continue
                if busy and not p.force:
                    skipped.append({"id": fid, "name": f["name"], "reason": tr("The file is in the queue")})
                    continue
                library.delete(fid)
            done += 1
        queue.changed()
        return {"done": done, "skipped": skipped}

    @r.post("/api/library/files", status_code=201)
    async def upload(files: list[UploadFile] = File(...), folder: str = Form("")):
        out = []
        tmpdir = Path(tempfile.mkdtemp(dir=library.root))
        try:
            for up in files:
                tmp = tmpdir / "upload"
                with open(tmp, "wb") as fh:
                    await asyncio.to_thread(shutil.copyfileobj, up.file, fh)
                try:
                    out.append(await asyncio.to_thread(library.add, tmp, up.filename or "print.gcode", folder))
                except ValueError as e:
                    raise HTTPException(400, f"{up.filename}: {e}")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        return out

    @r.get("/api/library/files/{fid}")
    def get_file(fid: int):
        f = library.get(fid) or nf(tr("File not found"))
        f["queued"] = [i for i in queue.items("active") if i["file_id"] == fid]
        return f

    @r.patch("/api/library/files/{fid}")
    def patch_file(fid: int, p: FilePatch):
        library.get(fid) or nf(tr("File not found"))
        library.update(fid, name=p.name.strip() if p.name else None, folder=p.folder, notes=p.notes, tags=p.tags)
        queue.changed()
        return library.get(fid)

    @r.delete("/api/library/files/{fid}", status_code=204)
    def delete_file(fid: int, force: bool = False):
        library.get(fid) or nf(tr("File not found"))
        busy = [i for i in queue.items("active") if i["file_id"] == fid]
        if any(i["printing"] for i in busy):
            raise HTTPException(409, tr("The file is being printed right now"))
        if busy and not force:
            raise HTTPException(409, tr("The file is in the queue. Remove it from the queue first."))
        library.delete(fid)
        queue.changed()

    @r.get("/api/library/files/{fid}/thumbnail")
    def thumbnail(fid: int, plate: int = 0):
        p = library.thumb_path(fid, plate)
        if plate and not p.exists():
            p = library.thumb_path(fid)
        if not p.exists():
            nf(tr("No picture"))
        return FileResponse(p, media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    @r.get("/api/library/files/{fid}/download")
    def download(fid: int):
        f = library.get(fid) or nf(tr("File not found"))
        return FileResponse(library.path(f), filename=f["filename"])

    # ---------------------------------------------------------------- queue
    @r.get("/api/queue/items")
    def list_items(status: str = "active", tag: str | None = None, eta: bool = True):
        items = queue.items(status, tag, with_eta=eta)
        views = manager.all_views()
        for it in items:
            it["waiting"] = queue.why_waiting(it, views) if it["status"] == "queued" else None
            it["blocked"] = queue.blocked(it, views)
        return items

    @r.post("/api/queue/items", status_code=201)
    def add_item(i: ItemIn):
        f = library.get(i.file_id) or nf(tr("The file isn't in the library"))
        plates = [p["index"] for p in f["plates"]] if i.plate == 0 and f["plates"] else [i.plate or 1]
        try:
            ids = [queue.add_item(i.file_id, i.copies, i.priority, i.tag, i.printer_id, i.group, i.note, plate,
                                  i.options, i.held, i.top) for plate in plates]
        except ValueError as e:
            raise HTTPException(400, str(e))
        return [queue.item(x) for x in ids]

    @r.get("/api/queue/items/{iid}")
    def get_item(iid: int):
        it = queue.item(iid) or nf()
        it["waiting"] = queue.why_waiting(it) if it["status"] == "queued" else None
        it["blocked"] = queue.blocked(it)
        it["fits"] = [{"printer_id": v["id"], "printer": v["name"], "ok": ok, "reason": why,
                       "slices": ok and queue._slices(v, it)}
                      for v in manager.all_views() for ok, why in [queue.fits(v, {**it, "held": False})]]
        return it

    @r.patch("/api/queue/items/{iid}")
    def patch_item(iid: int, p: ItemPatch):
        if p.priority is not None and p.priority not in PRIORITIES:
            raise HTTPException(400, tr("Unknown priority"))
        try:
            queue.update_item(iid, **p.model_dump(exclude_unset=True))
        except KeyError:
            nf()
        except ValueError as e:
            raise HTTPException(400, str(e))
        return queue.item(iid)

    @r.delete("/api/queue/items/{iid}", status_code=204)
    def delete_item(iid: int):
        queue.remove_item(iid) or nf()

    @r.post("/api/queue/items/{iid}/start")
    async def start_item(iid: int, s: StartIn):
        try:
            how = await queue.start_now(iid, s.printer_id)
        except ValueError as e:
            raise HTTPException(404, str(e))
        except AdapterError as e:
            raise HTTPException(409, str(e))
        return {**queue.item(iid), "start": how}

    @r.post("/api/queue/order")
    def order(o: OrderIn):
        queue.reorder(o.ids)
        return {"ok": True}

    @r.post("/api/queue/clear-done")
    def clear_done():
        return {"removed": queue.clear_done()}

    @r.get("/api/queue/plan")
    def plan(hours: int = 48):
        return queue.plan(max(1, min(hours, 24 * 7)))

    @r.get("/api/queue/upcoming")
    def upcoming(hours: int = 24, limit: int = 5):
        return queue.upcoming(max(1, min(hours, 24 * 7)), max(1, min(limit, 50)))

    @r.get("/api/queue/status")
    def status():
        items = queue.items("active")
        return {**queue.settings(), "log": list(queue.log)[:40],
                "counts": {"items": sum(1 for i in items if i["status"] == "queued"),
                           "copies_left": sum(i["remaining"] for i in items),
                           "printing": sum(i["printing"] for i in items),
                           "held": sum(1 for i in items if i["held"])}}

    @r.put("/api/queue/settings")
    def settings(s: SettingsIn):
        try:
            queue.update_settings(s.auto, s.schedule, s.max_failures)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return queue.settings()

    @r.put("/api/queue/printers/{pid}")
    def printer_pref(pid: int, p: PrinterPrefIn):
        db.get_printer(pid) or nf(tr("Printer not found"))
        queue.set_printer_auto(pid, p.auto)
        return queue.settings()

    @r.post("/api/queue/dispatch")
    async def dispatch():
        return {"started": await queue.dispatch()}

    @r.get("/api/queue/runs")
    def runs(limit: int = 100):
        return queue.runs(min(limit, 1000))

    return r
