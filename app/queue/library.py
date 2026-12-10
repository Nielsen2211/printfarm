"""File library: uploaded print files with their slicer metadata and thumbnail."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from ..db import Database
from .metadata import clean_model, has_mesh, model_meta, parse_file, thumbnail_of
from .search import Matcher, index_text, words
from ..i18n import tr

ALLOWED = (".gcode", ".3mf", ".gco", ".g", ".bgcode")
SLICEABLE = (".stl", ".obj", ".step", ".stp")   # 3D models kept for slicing in the app (and .3mf projects)
GCODE_ALIASES = (".gco", ".g")          # stored as .gcode, because printers only take that name
MODEL_EXT = (".amf", ".ply", ".f3d", ".blend", ".scad", ".skp", ".fbx", ".3ds")   # 3D models OrcaSlicer can't read
SORTS = ("relevance", "recent", "newest", "oldest", "name", "name_desc", "time", "time_desc",
         "filament", "filament_desc", "size_desc", "most_printed")
TIME_RANGES = {"short": (None, 3600), "medium": (3600, 4 * 3600), "long": (4 * 3600, 12 * 3600), "xlong": (12 * 3600, None)}


def display_name(filename: str) -> str:
    n = re.sub(r"(\.gcode)?\.3mf$|\.(gcode|gco|g|bgcode|stl|obj|step|stp)$", "", filename, flags=re.I)
    return n.replace("_", " ").strip() or filename


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^\w.\- ]", "_", name).strip() or "print.gcode"
    return name[:120]


def file_ext(filename: str) -> str:
    low = filename.lower()
    return ".3mf" if low.endswith(".3mf") else Path(low).suffix


def clean_folder(folder: str | None) -> str:
    """' Kunder / Ole/ ' -> 'Kunder/Ole'. A slash makes a subfolder."""
    parts = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"[/\\]", folder or "")]
    return "/".join(p for p in parts if p)[:200]


def clean_tags(tags) -> list[str]:
    """Trimmed, at most 40 characters, no duplicates (case ignored), at most 30."""
    if isinstance(tags, str):
        tags = tags.split(",")
    out: list[str] = []
    for t in tags or []:
        t = re.sub(r"\s+", " ", str(t)).strip().lstrip("#").strip()[:40]
        if t and t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out[:30]


def _hex_rgb(c: str):
    c = (c or "").lstrip("#")
    if len(c) < 6:
        return None
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _color_close(a: str, b: str, limit: float = 80) -> bool:
    x, y = _hex_rgb(a), _hex_rgb(b)
    return bool(x and y) and sum((i - j) ** 2 for i, j in zip(x, y)) ** 0.5 < limit


def _bar(values) -> str:
    return "|" + "|".join(values) + "|" if values else ""


def _unbar(s: str) -> list[str]:
    return [x for x in (s or "").split("|") if x]


class Library:
    def __init__(self, db: Database, root: Path):
        self.db = db
        self.root = Path(root)
        (self.root / "files").mkdir(parents=True, exist_ok=True)
        (self.root / "thumbs").mkdir(parents=True, exist_ok=True)
        self._upgrade()

    def _upgrade(self):
        """Files added before migration 9: fill the search columns, store .gco/.g as .gcode."""
        for r in self.db.query("SELECT id, filename, ext FROM library_files WHERE ext IN ('.gco', '.g')"):
            new = re.sub(r"\.(gco|g)$", ".gcode", r["filename"], flags=re.I)
            old_p, new_p = self.root / "files" / str(r["id"]) / r["filename"], self.root / "files" / str(r["id"]) / new
            try:
                if old_p.exists():
                    old_p.rename(new_p)
            except OSError:
                continue
            self.db.execute("UPDATE library_files SET filename = ?, ext = '.gcode' WHERE id = ?", (new, r["id"]))
        for r in self.db.query("SELECT id FROM library_files WHERE search_text = ''"):
            self.reindex(r["id"])

    # ---- paths ---------------------------------------------------
    def path(self, f: dict) -> Path:
        return self.root / "files" / str(f["id"]) / f["filename"]

    def thumb_path(self, fid: int, plate: int = 0) -> Path:
        return self.root / "thumbs" / (f"{fid}.png" if not plate else f"{fid}_{plate}.png")

    # ---- read ----------------------------------------------------
    @staticmethod
    def _filaments(meta: dict) -> tuple[list[str], list[str]]:
        types, colors = [], []
        for p in meta.get("plates") or []:
            for f in p.get("filaments") or []:
                if f.get("type") and f["type"] not in types:
                    types.append(f["type"])
                if f.get("color") and f["color"] not in colors:
                    colors.append(f["color"])
        return types, colors

    def _view(self, r: dict, tags: list[str] | None = None) -> dict:
        meta = json.loads(r.pop("meta") or "{}")
        for k in ("search_text", "filament_types", "colors"):
            r.pop(k, None)
        plates = meta.get("plates") or []
        types, colors = self._filaments(meta)
        if tags is None:
            tags = self.tags_of(r["id"])
        r.update(
            sliced=bool(r["sliced"]), has_thumb=bool(r["has_thumb"]),
            slicer=meta.get("slicer", ""), nozzle=meta.get("nozzle"), layer_height=meta.get("layer_height"),
            model=meta.get("model"), sliced_from=meta.get("sliced_from"), has_model=meta.get("has_model"),
            plates=plates, filament_types=types, colors=colors,
            filament_type="/".join(types), tags=tags,
            thumbnail_url=f"/api/library/files/{r['id']}/thumbnail" if r["has_thumb"] else None,
        )
        return r

    def _views(self, ids: list[int]) -> list[dict]:
        """Full views for ``ids``, in that order (one query for files, one for tags)."""
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        rows = {r["id"]: r for r in self.db.query(f"SELECT * FROM library_files WHERE id IN ({marks})", ids)}
        tags: dict[int, list[str]] = {}
        for t in self.db.query(f"SELECT file_id, tag FROM library_tags WHERE file_id IN ({marks}) ORDER BY tag COLLATE NOCASE", ids):
            tags.setdefault(t["file_id"], []).append(t["tag"])
        return [self._view(rows[i], tags.get(i, [])) for i in ids if i in rows]

    def tags_of(self, fid: int) -> list[str]:
        return [t["tag"] for t in self.db.query(
            "SELECT tag FROM library_tags WHERE file_id = ? ORDER BY tag COLLATE NOCASE", (fid,))]

    def list(self, q: str = "", folder: str | None = None, **filters) -> list[dict]:
        """Every matching file (no paging). See ``search`` for the filters."""
        return self.search(q, folder=folder, limit=None, **filters)["items"]

    def search(self, q: str = "", *, folder: str | None = None, sub: bool = True, tags=(), types=(), color: str = "",
               model: str = "", ext: str = "", sliced: bool | None = None, printed: str = "", time: str = "",
               sort: str = "", offset: int = 0, limit: int | None = 60, ids_only: bool = False) -> dict:
        """Search and filter the library.

        ``folder``: None = everywhere, "" = files without a folder, "A/B" = that folder (and its subfolders when ``sub``).
        ``tags``: every tag must be on the file. ``types``: any of these filament types. ``color``: a filament colour
        close to this hex colour. ``model``: sliced for this printer model. ``printed``: "never" | "yes".
        ``time``: short (< 1 h) | medium (1-4 h) | long (4-12 h) | xlong (> 12 h).
        ``sort``: one of SORTS; default relevance with a search text, otherwise recent (last printed or added).
        ``ids_only``: just the ids of every match, in order (for "select all").
        """
        where, params = ["1=1"], []
        if folder is not None:
            folder = clean_folder(folder)
            if folder and sub:
                where.append("(folder = ? OR substr(folder, 1, ?) = ?)")
                params += [folder, len(folder) + 1, folder + "/"]
            else:
                where.append("folder = ?")
                params.append(folder)
        for tag in clean_tags(list(tags)):
            where.append("EXISTS (SELECT 1 FROM library_tags t WHERE t.file_id = library_files.id AND t.tag = ?)")
            params.append(tag)
        types = [x.strip().upper() for x in types if x and x.strip()]
        if types:
            where.append("(" + " OR ".join("instr(upper(filament_types), ?) > 0" for _ in types) + ")")
            params += [f"|{x}|" for x in types]
        if model:
            where.append("(printer_model = ? COLLATE NOCASE OR printer_model = ? COLLATE NOCASE)")
            params += [model.strip(), clean_model(model)]
        if ext:
            ext = ext.lower() if ext.startswith(".") else "." + ext.lower()
            where.append("ext = ?")
            params.append(".gcode" if ext in GCODE_ALIASES else ext)
        if sliced is not None:
            where.append("sliced = ?")
            params.append(int(sliced))
        if printed == "never":
            where.append("print_count = 0")
        elif printed == "yes":
            where.append("print_count > 0")
        if time in TIME_RANGES:
            lo, hi = TIME_RANGES[time]
            where.append("est_time_s IS NOT NULL")
            if lo is not None:
                where.append("est_time_s >= ?")
                params.append(lo)
            if hi is not None:
                where.append("est_time_s < ?")
                params.append(hi)
        rows = self.db.query(
            "SELECT id, name, size, est_time_s, filament_g, print_count, last_printed_at, created_at, search_text, colors "
            f"FROM library_files WHERE {' AND '.join(where)}", params)
        if color:
            rows = [r for r in rows if any(_color_close(color, c) for c in _unbar(r["colors"]))]
        scores: dict[int, float] = {}
        matcher = None
        if q and q.strip():
            vocab: set[str] = set()
            for r in rows:
                vocab.update(words(r["search_text"].replace("\x1f", " ")))
            matcher = Matcher(q, vocab)
            if not matcher.empty:
                kept = []
                for r in rows:
                    s = matcher.score(r["search_text"])
                    if s is not None:
                        scores[r["id"]] = s
                        kept.append(r)
                rows = kept
        if sort not in SORTS:
            sort = "relevance" if scores else "recent"
        recent = lambda r: -(r["last_printed_at"] or r["created_at"])  # noqa: E731
        big = float("inf")
        keys = {
            "relevance": lambda r: (-scores.get(r["id"], 0), recent(r)),
            "recent": lambda r: (recent(r), -r["id"]),
            "newest": lambda r: (-r["created_at"], -r["id"]),
            "oldest": lambda r: (r["created_at"], r["id"]),
            "name": lambda r: (r["name"].casefold(), r["id"]),
            "time": lambda r: (r["est_time_s"] if r["est_time_s"] is not None else big, r["name"].casefold()),
            "time_desc": lambda r: (-(r["est_time_s"] or 0), r["name"].casefold()),
            "filament": lambda r: (r["filament_g"] if r["filament_g"] is not None else big, r["name"].casefold()),
            "filament_desc": lambda r: (-(r["filament_g"] or 0), r["name"].casefold()),
            "size_desc": lambda r: (-r["size"], r["name"].casefold()),
            "most_printed": lambda r: (-r["print_count"], recent(r)),
        }
        if sort == "name_desc":
            rows.sort(key=keys["name"], reverse=True)
        else:
            rows.sort(key=keys[sort])
        total = len(rows)
        if ids_only:
            return {"ids": [r["id"] for r in rows], "total": total, "sort": sort}
        offset = max(0, int(offset or 0))
        page = rows[offset:] if limit is None else rows[offset:offset + max(1, int(limit))]
        return {"items": self._views([r["id"] for r in page]), "total": total, "offset": offset,
                "limit": limit, "sort": sort}

    def has_model(self, f: dict) -> bool:
        """Is the 3D model in this .3mf, so it can be sliced again? Files uploaded before this was read are
        checked once and remembered."""
        if f.get("ext") != ".3mf":
            return False
        if f.get("has_model") is None:
            f["has_model"] = has_mesh(self.path(f))
            self.annotate(f["id"], has_model=f["has_model"])
        return bool(f["has_model"])

    def get(self, fid: int) -> dict | None:
        r = self.db.one("SELECT * FROM library_files WHERE id = ?", (fid,))
        return self._view(r) if r else None

    def folders(self) -> list[str]:
        """Every folder, parents included ("Kunder" for "Kunder/Ole"), sorted."""
        out: set[str] = set()
        for r in self.db.query("SELECT DISTINCT folder FROM library_files WHERE folder != ''"):
            parts = r["folder"].split("/")
            for i in range(1, len(parts) + 1):
                out.add("/".join(parts[:i]))
        return sorted(out, key=str.casefold)

    def facets(self) -> dict:
        """What there is to filter on, with counts: folders (incl. subfolders), tags, filament types, colours,
        printer models, file types, and how many files in all."""
        rows = self.db.query("SELECT folder, filament_types, colors, printer_model, ext, sliced, print_count FROM library_files")
        folders: dict[str, int] = {}
        types: dict[str, int] = {}
        colors: dict[str, int] = {}
        models: dict[str, int] = {}
        exts: dict[str, int] = {}
        for r in rows:
            if r["folder"]:
                parts = r["folder"].split("/")
                for i in range(1, len(parts) + 1):
                    k = "/".join(parts[:i])
                    folders[k] = folders.get(k, 0) + 1
            for t in _unbar(r["filament_types"]):
                types[t] = types.get(t, 0) + 1
            for c in _unbar(r["colors"]):
                colors[c] = colors.get(c, 0) + 1
            if r["printer_model"]:
                models[r["printer_model"]] = models.get(r["printer_model"], 0) + 1
            exts[r["ext"]] = exts.get(r["ext"], 0) + 1
        tags = self.db.query("SELECT tag, COUNT(*) AS n FROM library_tags GROUP BY tag ORDER BY tag COLLATE NOCASE")
        # similar colours merged: the most used shade stands for its neighbours
        merged: list[list] = []
        for c, n in sorted(colors.items(), key=lambda x: -x[1]):
            for m in merged:
                if _color_close(c, m[0], 40):
                    m[1] += n
                    break
            else:
                merged.append([c, n])
        by_count = lambda d: [{"value": k, "count": v} for k, v in sorted(d.items(), key=lambda x: (-x[1], x[0].casefold()))]  # noqa: E731
        return {
            "total": len(rows),
            "no_folder": sum(1 for r in rows if not r["folder"]),
            "folders": [{"path": k, "count": v} for k, v in sorted(folders.items(), key=lambda x: x[0].casefold())],
            "tags": [{"value": t["tag"], "count": t["n"]} for t in tags],
            "types": by_count(types),
            "colors": [{"value": c, "count": n} for c, n in merged[:24]],
            "models": by_count(models),
            "exts": by_count(exts),
            "not_sliced": sum(1 for r in rows if not r["sliced"]),
            "never_printed": sum(1 for r in rows if not r["print_count"]),
        }

    def plate_info(self, f: dict, plate: int) -> dict:
        for p in f.get("plates") or []:
            if p.get("index") == plate:
                return p
        return {"index": plate, "est_time_s": f.get("est_time_s"), "filament_g": f.get("filament_g"), "filaments": []}

    # ---- write ---------------------------------------------------
    def reindex(self, fid: int):
        """Refresh the search columns of one file (after add, rename, move, notes or tags)."""
        r = self.db.one("SELECT name, filename, folder, notes, meta, printer_model FROM library_files WHERE id = ?", (fid,))
        if not r:
            return
        meta = json.loads(r["meta"] or "{}")
        types, colors = self._filaments(meta)
        tags = self.tags_of(fid)
        text = index_text(r["name"], Path(r["filename"]).stem, r["folder"].replace("/", " "), r["notes"],
                          " ".join(tags), r["printer_model"], clean_model(r["printer_model"]), " ".join(types),
                          meta.get("slicer", ""))
        self.db.execute("UPDATE library_files SET search_text = ?, filament_types = ?, colors = ? WHERE id = ?",
                        (text, _bar(t.upper() for t in types), _bar(c.upper() for c in colors), fid))

    def add(self, tmp_path: Path, filename: str, folder: str = "") -> dict:
        """Add an uploaded file (already written to tmp_path). Same content twice -> existing entry
        with ``duplicate: True``."""
        filename = safe_filename(filename)
        ext = file_ext(filename)
        if ext in MODEL_EXT:
            raise ValueError(tr("{name} can't be sliced here. Save it as .stl, .obj, .step or .3mf, or slice it in "
                                "your own slicer and upload the .gcode or .3mf it makes.", name=filename))
        if ext not in ALLOWED and ext not in SLICEABLE:
            raise ValueError(tr("Only .gcode, .bgcode, .3mf, .stl, .obj and .step files can go in the library"))
        if ext == ".stp":
            filename, ext = filename[:-4] + ".step", ".step"
        if ext in GCODE_ALIASES:
            filename, ext = filename[: -len(ext)] + ".gcode", ".gcode"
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
        if ext in SLICEABLE:
            meta = model_meta(tmp_path, filename)
        else:
            meta = parse_file(tmp_path, filename)
        first = meta.plates[0] if meta.plates else None
        fid = self.db.execute(
            "INSERT INTO library_files (name, filename, ext, size, sha256, folder, meta, sliced, printer_model,"
            " est_time_s, filament_g, has_thumb, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (display_name(filename), filename, ext, tmp_path.stat().st_size, sha, clean_folder(folder),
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
        self.reindex(fid)
        v = self.get(fid)
        v["duplicate"] = False
        return v

    def update(self, fid: int, **fields):
        allowed = {k: v for k, v in fields.items() if k in ("name", "folder", "notes") and v is not None}
        if "folder" in allowed:
            allowed["folder"] = clean_folder(allowed["folder"])
        if allowed:
            cols = ", ".join(f"{k} = ?" for k in allowed)
            self.db.execute(f"UPDATE library_files SET {cols} WHERE id = ?", (*allowed.values(), fid))
        if fields.get("tags") is not None:
            self.set_tags(fid, fields["tags"], reindex=False)
        if allowed or fields.get("tags") is not None:
            self.reindex(fid)

    def set_tags(self, fid: int, tags, reindex: bool = True):
        self.db.execute("DELETE FROM library_tags WHERE file_id = ?", (fid,))
        for t in clean_tags(tags):
            self.db.execute("INSERT OR IGNORE INTO library_tags (file_id, tag) VALUES (?, ?)", (fid, t))
        if reindex:
            self.reindex(fid)

    def add_tags(self, fid: int, tags):
        self.set_tags(fid, self.tags_of(fid) + clean_tags(tags))

    def remove_tags(self, fid: int, tags):
        gone = {t.lower() for t in clean_tags(tags)}
        self.set_tags(fid, [t for t in self.tags_of(fid) if t.lower() not in gone])

    def rename_folder(self, old: str, new: str) -> int:
        """Rename or move a folder with its subfolders ("Kunder" -> "Ordrer/Kunder"). Returns how many files moved."""
        old, new = clean_folder(old), clean_folder(new)
        if not old or old == new:
            return 0
        rows = self.db.query("SELECT id, folder FROM library_files WHERE folder = ? OR substr(folder, 1, ?) = ?",
                             (old, len(old) + 1, old + "/"))
        for r in rows:
            self.db.execute("UPDATE library_files SET folder = ? WHERE id = ?",
                            (clean_folder(new + r["folder"][len(old):]), r["id"]))
            self.reindex(r["id"])
        return len(rows)

    def delete(self, fid: int):
        self.db.execute("DELETE FROM library_tags WHERE file_id = ?", (fid,))
        self.db.execute("DELETE FROM library_files WHERE id = ?", (fid,))
        shutil.rmtree(self.root / "files" / str(fid), ignore_errors=True)
        for t in self.root.joinpath("thumbs").glob(f"{fid}.png"):
            t.unlink(missing_ok=True)
        for t in self.root.joinpath("thumbs").glob(f"{fid}_*.png"):
            t.unlink(missing_ok=True)

    def copy_thumbnail(self, src: int, dest: int):
        """Give ``dest`` the picture of ``src`` (a sliced file without its own picture gets the model's)."""
        try:
            shutil.copyfile(self.thumb_path(src), self.thumb_path(dest))
        except OSError:
            return
        self.db.execute("UPDATE library_files SET has_thumb = 1 WHERE id = ?", (dest,))

    def annotate(self, fid: int, **fields):
        """Add keys to a file's metadata (e.g. ``sliced_from`` for a file the app sliced)."""
        r = self.db.one("SELECT meta FROM library_files WHERE id = ?", (fid,))
        if not r:
            return
        meta = json.loads(r["meta"] or "{}")
        meta.update(fields)
        self.db.execute("UPDATE library_files SET meta = ? WHERE id = ?", (json.dumps(meta), fid))

    def meta(self, fid: int) -> dict:
        """A file's whole metadata (empty for an unknown file)."""
        r = self.db.one("SELECT meta FROM library_files WHERE id = ?", (fid,))
        try:
            return json.loads(r["meta"] or "{}") if r else {}
        except ValueError:
            return {}

    def add_key(self, fid: int, key: str, keep: int = 20):
        """Remember that ``fid`` is the result of slicing with ``key`` (meta ``auto_keys``, see app/slicer/autoslice.py)."""
        r = self.db.one("SELECT meta FROM library_files WHERE id = ?", (fid,))
        if not r:
            return
        meta = json.loads(r["meta"] or "{}")
        keys = [k for k in meta.get("auto_keys") or [] if k != key] + [key]
        meta["auto_keys"] = keys[-keep:]
        self.db.execute("UPDATE library_files SET meta = ? WHERE id = ?", (json.dumps(meta), fid))

    def by_key(self, key: str) -> int | None:
        r = self.db.one("SELECT f.id FROM library_files f, json_each(f.meta, '$.auto_keys') k WHERE k.value = ? "
                        "ORDER BY f.id DESC LIMIT 1", (key,))
        return r["id"] if r else None

    def mark_printed(self, fid: int):
        self.db.execute("UPDATE library_files SET print_count = print_count + 1, last_printed_at = ? WHERE id = ?",
                        (time.time(), fid))
