"""SQLite storage. Schema changes go in MIGRATIONS (append only, never edit old ones)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

MIGRATIONS: list[str] = [
    # 1: printers and print history
    """
    CREATE TABLE printers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        group_name TEXT NOT NULL DEFAULT '',
        position INTEGER NOT NULL DEFAULT 0,
        model TEXT NOT NULL DEFAULT '',
        config TEXT NOT NULL DEFAULT '{}',
        enabled INTEGER NOT NULL DEFAULT 1,
        plate_clear_pending INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE print_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        name TEXT,
        started_at REAL NOT NULL,
        ended_at REAL,
        outcome TEXT  -- NULL while running, then 'success' | 'failed' | 'cancelled'
    );
    CREATE INDEX print_jobs_printer ON print_jobs(printer_id, started_at);
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    # 2: file library and print queue (app/queue)
    """
    CREATE TABLE IF NOT EXISTS library_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        filename TEXT NOT NULL,
        ext TEXT NOT NULL,
        size INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        folder TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        meta TEXT NOT NULL DEFAULT '{}',
        sliced INTEGER NOT NULL DEFAULT 0,
        printer_model TEXT NOT NULL DEFAULT '',
        est_time_s INTEGER,
        filament_g REAL,
        has_thumb INTEGER NOT NULL DEFAULT 0,
        print_count INTEGER NOT NULL DEFAULT 0,
        last_printed_at REAL,
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS library_files_sha ON library_files(sha256);
    CREATE TABLE IF NOT EXISTS queue_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_id INTEGER NOT NULL REFERENCES library_files(id) ON DELETE CASCADE,
        plate INTEGER NOT NULL DEFAULT 1,
        copies INTEGER NOT NULL DEFAULT 1,
        done INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        fail_streak INTEGER NOT NULL DEFAULT 0,
        priority INTEGER NOT NULL DEFAULT 0,
        position REAL NOT NULL,
        held INTEGER NOT NULL DEFAULT 0,
        hold_reason TEXT,
        printer_id INTEGER REFERENCES printers(id) ON DELETE SET NULL,
        group_name TEXT,
        tag TEXT,
        note TEXT NOT NULL DEFAULT '',
        options TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'queued',  -- queued | done | cancelled
        created_at REAL NOT NULL,
        finished_at REAL
    );
    CREATE INDEX IF NOT EXISTS queue_items_status ON queue_items(status, priority, position);
    CREATE INDEX IF NOT EXISTS queue_items_tag ON queue_items(tag);
    CREATE TABLE IF NOT EXISTS queue_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER NOT NULL REFERENCES queue_items(id) ON DELETE CASCADE,
        printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        print_job_id INTEGER,
        started_at REAL NOT NULL,
        ended_at REAL,
        outcome TEXT,  -- NULL while running, then success | failed | cancelled | error
        error TEXT
    );
    CREATE INDEX IF NOT EXISTS queue_runs_open ON queue_runs(printer_id, ended_at);
    CREATE TABLE IF NOT EXISTS queue_printers (
        printer_id INTEGER PRIMARY KEY REFERENCES printers(id) ON DELETE CASCADE,
        auto INTEGER NOT NULL DEFAULT 1
    );
    """,
]


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.lock = threading.Lock()
        self._migrate()

    def _migrate(self):
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            with self.lock:
                self.conn.executescript("BEGIN;" + sql + f"; PRAGMA user_version = {i}; COMMIT;")

    def query(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql: str, params=()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, params)
            return cur.lastrowid

    # ---- printers ----------------------------------------------------
    def list_printers(self) -> list[dict]:
        rows = self.query("SELECT * FROM printers ORDER BY group_name, position, name")
        for r in rows:
            r["config"] = json.loads(r["config"])
        return rows

    def get_printer(self, pid: int) -> dict | None:
        r = self.one("SELECT * FROM printers WHERE id = ?", (pid,))
        if r:
            r["config"] = json.loads(r["config"])
        return r

    def add_printer(self, name, kind, group_name="", position=0, model="", config=None) -> int:
        return self.execute(
            "INSERT INTO printers (name, kind, group_name, position, model, config, created_at) VALUES (?,?,?,?,?,?,?)",
            (name, kind, group_name, position, model, json.dumps(config or {}), time.time()),
        )

    def update_printer(self, pid: int, **fields):
        if "config" in fields:
            fields["config"] = json.dumps(fields["config"])
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.execute(f"UPDATE printers SET {cols} WHERE id = ?", (*fields.values(), pid))

    def delete_printer(self, pid: int):
        self.execute("DELETE FROM printers WHERE id = ?", (pid,))

    # ---- print history -----------------------------------------------
    def open_job(self, printer_id: int) -> dict | None:
        return self.one("SELECT * FROM print_jobs WHERE printer_id = ? AND ended_at IS NULL "
                        "ORDER BY started_at DESC LIMIT 1", (printer_id,))

    def start_job(self, printer_id: int, name: str | None) -> int:
        return self.execute("INSERT INTO print_jobs (printer_id, name, started_at) VALUES (?,?,?)",
                            (printer_id, name, time.time()))

    def end_job(self, job_id: int, outcome: str):
        self.execute("UPDATE print_jobs SET ended_at = ?, outcome = ? WHERE id = ?", (time.time(), outcome, job_id))

    def history(self, limit=100, printer_id: int | None = None) -> list[dict]:
        where, params = "", []
        if printer_id is not None:
            where, params = "WHERE j.printer_id = ?", [printer_id]
        return self.query(
            f"SELECT j.*, p.name AS printer_name FROM print_jobs j JOIN printers p ON p.id = j.printer_id "
            f"{where} ORDER BY j.started_at DESC LIMIT ?", (*params, limit))
