"""File library: uploaded print files with their slicer metadata and thumbnail."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from ..db import Database
from .metadata import FileMeta, parse_file, thumbnail_of
from ..i18n import tr

ALLOWED = (".gcode", ".3mf", ".gco", ".g", ".bgcode")


def display_name(filename: str) -> str:
    n = re.sub(r"(\.gcode)?\.3mf$|\.(gcode|gco|g|bgcode)$", "", filename, flags=re.I)
    return n.replace("_", " ").strip() or filename


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^\w.\- ]", "_", name).strip() or "print.gcode"
    return name[:120]


def file_ext(filename: str) -> str:
    low = filename.lower()
    return ".3mf" if low.endswith(".3mf") else Path(low).suffix


class Library:
    def __init__(self, db: Database, root: Path):
        self.db = db
        self.root = Path(root)
        (self.root / "files").mkdir(parents=True, exist_ok=True)
        (self.root / "thumbs").mkdir(parents=True, exist_ok=True)

    # ---- paths ---------------------------------------------------
    def path(self, f: dict) -> Path:
        return self.root / "files" / str(f["id"]) / f["filename"]

    def thumb_path(self, fid: int, plate: int = 0) -> Path:
        return self.root / "thumbs" / (f"{fid}.png" if not plate else f"{fid}_{plate}.png")

    # ---- read ----------------------------------------------------
    def _view(self, r: dict) -> dict:
        meta = json.loads(r.pop("meta") or "{}")
        plates = meta.get("plates") or []
        types, colors = [], []
        for p in plates:
            for f in p.get("filaments") or []:
                if f.get("type") and f["type"] not in types:
                    types.append(f["type"])
                if f.get("color") and f["color"] not in colors:
                    colors.append(f["color"])
        r.update(
            sliced=bool(r["sliced"]), has_thumb=bool(r["has_thumb"]),
            slicer=meta.get("slicer", ""), nozzle=meta.get("nozzle"), layer_height=meta.get("layer_height"),
            plates=plates, filament_types=types, colors=colors,
            filament_type="/".join(types),
            thumbnail_url=f"/api/library/files/{r['id']}/thumbnail" if r["has_thumb"] else None,
        )
        return r

    def list(self, q: str = "", folder: str | None = None) -> list[dict]:
        where, params = ["1=1"], []
        if q:
            where.append("(name LIKE ? OR filename LIKE ? OR notes LIKE ?)")
            params += [f"%{q}%"] * 3
        if folder is not None:
            where.append("folder = ?")
            params.append(folder)
        rows = self.db.query(f"SELECT * FROM library_files WHERE {' AND '.join(where)} "
                             "ORDER BY COALESCE(last_printed_at, created_at) DESC, id DESC", params)
        return [self._view(r) for r in rows]

    def get(self, fid: int) -> dict | None:
        r = self.db.one("SELECT * FROM library_files WHERE id = ?", (fid,))
        return self._view(r) if r else None

    def folders(self) -> list[str]:
        return [r["folder"] for r in self.db.query(
            "SELECT DISTINCT folder FROM library_files WHERE folder != '' ORDER BY folder")]

    def plate_info(self, f: dict, plate: int) -> dict:
        for p in f.get("plates") or []:
            if p.get("index") == plate:
                return p
        return {"index": plate, "est_time_s": f.get("est_time_s"), "filament_g": f.get("filament_g"), "filaments": []}

    # ---- write ---------------------------------------------------
    def add(self, tmp_path: Path, filename: str, folder: str = "") -> dict:
        """Add an uploaded file (already written to tmp_path). Same content twice -> existing entry
        with ``duplicate: True``."""
        filename = safe_filename(filename)
        ext = file_ext(filename)
        if ext not in ALLOWED:
            raise ValueError(tr("Only .gcode and .3mf files can go in the library"))
        h = hashlib.sha256()
        with open(tmp_path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
        dup = self.db.one("SELECT id FROM library_files WHERE sha256 = ?", (sha,))
        if dup:
            v = self.get(dup["id"])
            v["duplicate"] = True
            return v
        meta: FileMeta = parse_file(tmp_path, filename)
        first = meta.plates[0] if meta.plates else None
        fid = self.db.execute(
            "INSERT INTO library_files (name, filename, ext, size, sha256, folder, meta, sliced, printer_model,"
            " est_time_s, filament_g, has_thumb, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (display_name(filename), filename, ext, tmp_path.stat().st_size, sha, folder.strip(),
             json.dumps(meta.to_dict()), int(meta.sliced), meta.printer_model,
             first.est_time_s if first else None, first.filament_g if first else None,
             int(thumbnail_of(meta) is not None), time.time()))
        dest = self.root / "files" / str(fid)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_path), dest / filename)
        main_thumb = thumbnail_of(meta)
        if main_thumb:
            self.thumb_path(fid).write_bytes(main_thumb)
        for p in meta.plates:
            if p.thumbnail and len(meta.plates) > 1:
                self.thumb_path(fid, p.index).write_bytes(p.thumbnail)
        v = self.get(fid)
        v["duplicate"] = False
        return v

    def update(self, fid: int, **fields):
        allowed = {k: v for k, v in fields.items() if k in ("name", "folder", "notes") and v is not None}
        if allowed:
            cols = ", ".join(f"{k} = ?" for k in allowed)
            self.db.execute(f"UPDATE library_files SET {cols} WHERE id = ?", (*allowed.values(), fid))

    def delete(self, fid: int):
        self.db.execute("DELETE FROM library_files WHERE id = ?", (fid,))
        shutil.rmtree(self.root / "files" / str(fid), ignore_errors=True)
        for t in self.root.joinpath("thumbs").glob(f"{fid}.png"):
            t.unlink(missing_ok=True)
        for t in self.root.joinpath("thumbs").glob(f"{fid}_*.png"):
            t.unlink(missing_ok=True)

    def mark_printed(self, fid: int):
        self.db.execute("UPDATE library_files SET print_count = print_count + 1, last_printed_at = ? WHERE id = ?",
                        (time.time(), fid))
