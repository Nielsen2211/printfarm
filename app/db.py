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
    # 2: filament stock, filament use per print, print notes, phone notifications
    """
    CREATE TABLE filament_spools (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        brand TEXT NOT NULL DEFAULT '',
        material TEXT NOT NULL,
        color_name TEXT NOT NULL DEFAULT '',
        color_hex TEXT NOT NULL DEFAULT '#888888',
        diameter REAL NOT NULL DEFAULT 1.75,
        net_weight_g REAL NOT NULL DEFAULT 1000,
        empty_spool_g REAL NOT NULL DEFAULT 250,
        remaining_g REAL NOT NULL DEFAULT 1000,
        price REAL NOT NULL DEFAULT 0,          -- price paid for the spool
        state TEXT NOT NULL DEFAULT 'sealed',   -- sealed | opened | drying | dried | loaded | empty
        printer_id INTEGER REFERENCES printers(id) ON DELETE SET NULL,
        slot INTEGER,                           -- AMS/tool slot, 0-based
        location TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        opened_at REAL,
        dried_at REAL,
        dry_until REAL,
        dry_temp INTEGER,
        emptied_at REAL,
        created_at REAL NOT NULL
    );
    CREATE INDEX filament_spools_printer ON filament_spools(printer_id);
    CREATE TABLE filament_targets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        material TEXT NOT NULL,
        color_name TEXT NOT NULL DEFAULT '',
        min_spools INTEGER NOT NULL DEFAULT 1,
        UNIQUE (material, color_name)
    );
    CREATE TABLE filament_job_meta (
        job_id INTEGER PRIMARY KEY REFERENCES print_jobs(id) ON DELETE CASCADE,
        filename TEXT,
        est_grams TEXT,      -- JSON list, grams per filament from the sliced file
        est_time_s INTEGER,
        material TEXT,
        colors TEXT,         -- JSON list of hex colours per filament
        slots TEXT,          -- JSON list, printer slot used for each filament
        ams_start TEXT       -- JSON, AMS remain % per slot when the job started
    );
    CREATE TABLE filament_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES print_jobs(id) ON DELETE CASCADE,
        spool_id INTEGER REFERENCES filament_spools(id) ON DELETE SET NULL,
        material TEXT NOT NULL DEFAULT '',
        color_hex TEXT NOT NULL DEFAULT '',
        grams REAL NOT NULL,
        cost REAL NOT NULL DEFAULT 0,
        source TEXT NOT NULL DEFAULT 'file'  -- file | ams | manual
    );
    CREATE INDEX filament_usage_job ON filament_usage(job_id);
    CREATE TABLE stats_job_notes (
        job_id INTEGER PRIMARY KEY REFERENCES print_jobs(id) ON DELETE CASCADE,
        error TEXT,          -- what the printer reported when the job ended
        progress REAL,       -- % done when the job ended
        reason TEXT,         -- failure category picked by the user
        note TEXT
    );
    CREATE TABLE notify_channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        config TEXT NOT NULL DEFAULT '{}',
        events TEXT NOT NULL DEFAULT '[]',
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at REAL NOT NULL
    );
    CREATE TABLE notify_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL NOT NULL,
        channel_id INTEGER REFERENCES notify_channels(id) ON DELETE CASCADE,
        event TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        ok INTEGER NOT NULL,
        error TEXT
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

