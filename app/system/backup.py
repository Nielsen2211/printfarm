"""Backups of everything Spoolmill stores: the database and the files in the data folder.

A backup is one zip file in ``<data>/backups``::

    manifest.json   what it is (version, schema, when, counts)
    printfarm.db    a consistent copy of the database (SQLite online backup)
    files/...       the rest of the data folder (the file library, ...), optional

Restoring never swaps the database under a running app. ``stage_restore`` unpacks a checked backup to
``<data>/restore-pending`` and the app restarts; ``apply_pending_restore`` puts it in place on the next
start, before the database is opened.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from .. import __version__
from ..db import MIGRATIONS
from ..i18n import tr

DB_NAME = "printfarm.db"
BACKUP_DIR = "backups"
PENDING_DIR = "restore-pending"
RESTORED_MARK = "restored.json"
# Never copied into a backup or touched by a restore.
SKIP = (BACKUP_DIR, PENDING_DIR, RESTORED_MARK, "update-state.json", "restore-previous", DB_NAME, "tmp", ".",
        "slicer")   # slicer: OrcaSlicer itself (hundreds of MB), installed again with one click
KINDS = ("manual", "auto", "before-update", "before-restore", "uploaded")
# Spoolmill was called PrintFarm before: backups from then (printfarm-....zip, app "printfarm") still list and restore
NAME_RE = re.compile(r"^(?:spoolmill|printfarm)-\d{8}-\d{6}(?:-\d+)?-[a-z-]+\.zip$")  # legacy-name
APPS = ("spoolmill", "printfarm")  # legacy-name
STORED_EXT = {".3mf", ".png", ".jpg", ".jpeg", ".zip", ".gz", ".mp4", ".webp"}  # already compressed


class BackupError(Exception):
    """Shown to the user as-is."""


def _skip(rel: Path) -> bool:
    top = rel.parts[0]
    return top.startswith(SKIP) or rel.suffix in (".tmp", ".part")


def data_files(data_dir: Path) -> list[Path]:
    """Files in the data folder that belong in a backup (relative paths), without the database."""
    out = []
    for root, dirs, files in os.walk(data_dir):
        rel_root = Path(root).relative_to(data_dir)
        dirs[:] = [d for d in dirs if not (rel_root == Path(".") and _skip(Path(d)))]
        for f in files:
            rel = rel_root / f
            if not _skip(rel):
                out.append(rel)
    return sorted(out)


def _schema_version(path: Path) -> int:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _counts(con: sqlite3.Connection) -> dict:
    out = {}
    for key, table in (("printers", "printers"), ("prints", "print_jobs"), ("files", "library_files"),
                       ("spools", "filament_spools"), ("orders", "business_orders")):
        try:
            out[key] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except sqlite3.Error:
            pass
    return out


def read_manifest(zf: zipfile.ZipFile) -> dict:
    try:
        m = json.loads(zf.read("manifest.json"))
    except (KeyError, ValueError):
        raise BackupError(tr("This file is not a Spoolmill backup (manifest.json is missing)."))
    if m.get("app") not in APPS or DB_NAME not in zf.namelist():
        raise BackupError(tr("This file is not a Spoolmill backup."))
    return m


class BackupStore:
    def __init__(self, data_dir: Path, db):
        self.data_dir = Path(data_dir)
        self.db = db
        self.dir = self.data_dir / BACKUP_DIR
        self.lock = threading.Lock()

    # ---- create -------------------------------------------------------
    def _new_name(self, kind: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path, n = self.dir / f"spoolmill-{stamp}-{kind}.zip", 1
        while path.exists():
            n += 1
            path = self.dir / f"spoolmill-{stamp}-{n}-{kind}.zip"
        return path

    def create(self, kind: str = "manual", include_files: bool = True) -> dict:
        """Write a backup zip and return its entry. Safe while printers are running."""
        if kind not in KINDS:
            raise ValueError(kind)
        if not self.lock.acquire(blocking=False):
            raise BackupError(tr("A backup is already running. Wait a moment."))
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            path = self._new_name(kind)
            tmp_db = Path(tempfile.mkdtemp(dir=self.data_dir, prefix="tmp-backup-")) / DB_NAME
            part = path.with_suffix(".part")
            try:
                dst = sqlite3.connect(tmp_db)
                with self.db.lock:
                    self.db.conn.backup(dst)
                counts = _counts(dst)
                schema = dst.execute("PRAGMA user_version").fetchone()[0]
                dst.close()
                files = data_files(self.data_dir) if include_files else []
                manifest = {
                    "app": "spoolmill", "format": 1, "version": __version__, "schema": schema,
                    "created_at": time.time(), "kind": kind, "host": socket.gethostname(),
                    "includes_files": include_files, "file_count": len(files),
                    "files_bytes": sum((self.data_dir / f).stat().st_size for f in files), "counts": counts,
                }
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                    zf.writestr("manifest.json", json.dumps(manifest, indent=2))
                    zf.write(tmp_db, DB_NAME)
                    for rel in files:
                        src = self.data_dir / rel
                        try:
                            zf.write(src, "files/" + rel.as_posix(),
                                     zipfile.ZIP_STORED if rel.suffix.lower() in STORED_EXT else zipfile.ZIP_DEFLATED)
                        except FileNotFoundError:
                            pass  # deleted while we were copying
                part.replace(path)
            except OSError as e:
                part.unlink(missing_ok=True)
                raise BackupError(tr("The backup could not be saved: {error}", error=e.strerror or e))
            finally:
                shutil.rmtree(tmp_db.parent, ignore_errors=True)
            return self.entry(path)
        finally:
            self.lock.release()

    # ---- list / inspect -----------------------------------------------
    def path(self, name: str) -> Path:
        if not NAME_RE.match(name or ""):
            raise BackupError(tr("Unknown backup."))
        p = self.dir / name
        if not p.is_file():
            raise BackupError(tr("That backup no longer exists."))
        return p

    def entry(self, path: Path) -> dict:
        st = path.stat()
        info = {"name": path.name, "size": st.st_size, "created_at": st.st_mtime, "kind": "manual"}
        try:
            with zipfile.ZipFile(path) as zf:
                m = read_manifest(zf)
            info.update(created_at=m.get("created_at", st.st_mtime), kind=m.get("kind", "manual"),
                        version=m.get("version"), schema=m.get("schema"), counts=m.get("counts", {}),
                        includes_files=m.get("includes_files", False), host=m.get("host", ""))
            if path.name.endswith("-uploaded.zip"):
                info.update(kind="uploaded", made_as=m.get("kind"))
        except (zipfile.BadZipFile, BackupError, OSError):
            info["broken"] = True
        return info

    def list(self) -> list[dict]:
        if not self.dir.is_dir():
            return []
        items = [self.entry(p) for p in self.dir.glob("*.zip") if NAME_RE.match(p.name)]
        return sorted(items, key=lambda e: e["created_at"], reverse=True)

    def delete(self, name: str):
        self.path(name).unlink()

    def prune(self, keep: int, kind: str = "auto") -> list[str]:
        """Keep the newest ``keep`` backups of one kind; returns the names removed."""
        old = [e for e in self.list() if e["kind"] == kind][max(keep, 1):]
        for e in old:
            (self.dir / e["name"]).unlink(missing_ok=True)
        return [e["name"] for e in old]

    # ---- upload / restore ---------------------------------------------
    def check(self, path: Path) -> dict:
        """Validate a backup file. Returns its manifest or raises BackupError with the reason."""
        try:
            with zipfile.ZipFile(path) as zf:
                m = read_manifest(zf)
                for n in zf.namelist():
                    if n.startswith("/") or ".." in Path(n).parts or "\\" in n:
                        raise BackupError(tr("The backup contains invalid file names."))
                tmp = Path(tempfile.mkdtemp(dir=self.data_dir, prefix="tmp-check-"))
                try:
                    zf.extract(DB_NAME, tmp)
                    con = sqlite3.connect(tmp / DB_NAME)
                    try:
                        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
                        schema = con.execute("PRAGMA user_version").fetchone()[0]
                        con.execute("SELECT COUNT(*) FROM printers")
                    except sqlite3.DatabaseError:
                        raise BackupError(tr("The database in the backup is damaged."))
                    finally:
                        con.close()
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        except zipfile.BadZipFile:
            raise BackupError(tr("The file is not a valid zip file. Was the download interrupted?"))
        if ok != "ok":
            raise BackupError(tr("The database in the backup is damaged."))
        if schema > len(MIGRATIONS):
            raise BackupError(tr("The backup was made with a newer Spoolmill ({version}). Update Spoolmill first, "
                                 "then try again.", version=m.get("version", "?")))
        return m

    def add_upload(self, src: Path) -> dict:
        """Check an uploaded file and keep it next to the other backups."""
        m = self.check(src)
        self.dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(m.get("created_at") or time.time()).strftime("%Y%m%d-%H%M%S")
        dst, n = self.dir / f"spoolmill-{stamp}-uploaded.zip", 1
        while dst.exists():
            n += 1
            dst = self.dir / f"spoolmill-{stamp}-{n}-uploaded.zip"
        shutil.move(str(src), dst)
        return self.entry(dst)

    def stage_restore(self, name: str) -> dict:
        """Unpack a backup so the next start uses it. The caller takes a safety backup and restarts."""
        path = self.path(name)
        m = self.check(path)
        pending = self.data_dir / PENDING_DIR
        shutil.rmtree(pending, ignore_errors=True)
        tmp = self.data_dir / (PENDING_DIR + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(path) as zf:
            zf.extractall(tmp)
        (tmp / "restore.json").write_text(json.dumps({"name": name, "manifest": m, "staged_at": time.time()}))
        tmp.rename(pending)
        return m


def apply_pending_restore(data_dir: Path) -> dict | None:
    """Put a staged backup in place. Call before the database is opened. Returns what was restored."""
    data_dir = Path(data_dir)
    pending = data_dir / PENDING_DIR
    if not (pending / DB_NAME).is_file():
        shutil.rmtree(pending, ignore_errors=True)
        return None
    info = json.loads((pending / "restore.json").read_text()) if (pending / "restore.json").is_file() else {}
    m = info.get("manifest", {})
    # Keep what is there now until the restore is done, so a crash halfway cannot lose data.
    prev = data_dir / f"restore-previous-{int(time.time())}"
    prev.mkdir(exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        f = data_dir / (DB_NAME + suffix)
        if f.exists():
            f.rename(prev / f.name)
    files_dir = pending / "files"
    if m.get("includes_files", True) and files_dir.is_dir():
        for child in list(data_dir.iterdir()):
            if child.name != prev.name and not _skip(Path(child.name)):
                child.rename(prev / child.name)
        for child in files_dir.iterdir():
            child.rename(data_dir / child.name)
    (pending / DB_NAME).rename(data_dir / DB_NAME)
    (data_dir / RESTORED_MARK).write_text(json.dumps({
        "name": info.get("name"), "created_at": m.get("created_at"), "version": m.get("version"),
        "restored_at": time.time()}))
    shutil.rmtree(pending, ignore_errors=True)
    shutil.rmtree(prev, ignore_errors=True)
    return m
