"""SQLite storage. Schema changes go in MIGRATIONS (append only, never edit old ones)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .vault import Vault, VaultError, is_encrypted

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
    # business module (app/business): products, production runs, stock ledger, orders, boxes, packages
    """
    CREATE TABLE IF NOT EXISTS business_products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        sku TEXT NOT NULL DEFAULT '',
        file_id INTEGER,                      -- file in the queue's library, if any
        file_match TEXT NOT NULL DEFAULT '',  -- print job name that counts as this product
        units_per_plate INTEGER NOT NULL DEFAULT 1,
        plate_minutes REAL NOT NULL DEFAULT 0,
        filament_g REAL NOT NULL DEFAULT 0,   -- per plate
        price REAL NOT NULL DEFAULT 0,        -- sales price per unit
        unit_cost REAL,                       -- NULL: computed from filament
        weight_g REAL NOT NULL DEFAULT 0,     -- one unit, ready to pack
        length_mm REAL NOT NULL DEFAULT 0,
        width_mm REAL NOT NULL DEFAULT 0,
        height_mm REAL NOT NULL DEFAULT 0,
        min_stock INTEGER NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '',
        archived INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS business_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        number TEXT NOT NULL,
        channel TEXT NOT NULL DEFAULT '',
        customer TEXT NOT NULL DEFAULT '',
        company TEXT NOT NULL DEFAULT '',
        address TEXT NOT NULL DEFAULT '',
        zip TEXT NOT NULL DEFAULT '',
        city TEXT NOT NULL DEFAULT '',
        country TEXT NOT NULL DEFAULT 'Danmark',
        email TEXT NOT NULL DEFAULT '',
        phone TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open',  -- open | packed | shipped | cancelled
        due_date TEXT,
        carrier TEXT NOT NULL DEFAULT '',
        tracking TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        packed_at REAL,
        shipped_at REAL
    );
    CREATE TABLE IF NOT EXISTS business_order_lines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES business_orders(id) ON DELETE CASCADE,
        product_id INTEGER NOT NULL REFERENCES business_products(id),
        qty INTEGER NOT NULL,
        unit_price REAL NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS business_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL REFERENCES business_products(id),
        order_id INTEGER REFERENCES business_orders(id) ON DELETE SET NULL,
        target INTEGER NOT NULL,
        good INTEGER NOT NULL DEFAULT 0,
        scrap INTEGER NOT NULL DEFAULT 0,
        plates_ok INTEGER NOT NULL DEFAULT 0,
        plates_failed INTEGER NOT NULL DEFAULT 0,
        printers INTEGER NOT NULL DEFAULT 1,  -- printers planned in parallel, for the estimate
        status TEXT NOT NULL DEFAULT 'active', -- planned | active | paused | done | cancelled
        queued INTEGER NOT NULL DEFAULT 0,     -- plates were sent to the print queue
        due_date TEXT,
        note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        started_at REAL,
        completed_at REAL
    );
    CREATE TABLE IF NOT EXISTS business_stock_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL REFERENCES business_products(id) ON DELETE CASCADE,
        qty INTEGER NOT NULL,
        reason TEXT NOT NULL,  -- produced | adjust | packed | unpacked | scrap
        run_id INTEGER REFERENCES business_runs(id) ON DELETE SET NULL,
        order_id INTEGER REFERENCES business_orders(id) ON DELETE SET NULL,
        note TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS business_stock_moves_product ON business_stock_moves(product_id);
    CREATE TABLE IF NOT EXISTS business_boxes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        length_mm REAL NOT NULL,
        width_mm REAL NOT NULL,
        height_mm REAL NOT NULL,
        max_weight_g REAL NOT NULL DEFAULT 20000,
        box_weight_g REAL NOT NULL DEFAULT 0,
        cost REAL NOT NULL DEFAULT 0,
        stock INTEGER,                         -- NULL: not tracked
        archived INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS business_packages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL REFERENCES business_orders(id) ON DELETE CASCADE,
        box_id INTEGER REFERENCES business_boxes(id) ON DELETE SET NULL,
        box_name TEXT NOT NULL DEFAULT '',
        contents TEXT NOT NULL DEFAULT '[]',  -- JSON [{product_id, qty}]
        weight_g REAL NOT NULL DEFAULT 0,
        tracking TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL
    );
    """,
    # 3: filament stock, filament use per print, print notes, phone notifications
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
    # 4: file library and print queue (app/queue)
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
    # maintenance (app/maintenance): reminders by print hours / jobs / days, maintenance mode, log
    """
    CREATE TABLE IF NOT EXISTS maint_printers (
        printer_id INTEGER PRIMARY KEY REFERENCES printers(id) ON DELETE CASCADE,
        mode INTEGER NOT NULL DEFAULT 0,        -- 1: in maintenance, takes no new prints
        mode_since REAL,
        mode_note TEXT NOT NULL DEFAULT '',
        hours_offset REAL NOT NULL DEFAULT 0,   -- print hours before Spoolmill knew the printer
        seeded INTEGER NOT NULL DEFAULT 0       -- recommended tasks were added once
    );
    CREATE TABLE IF NOT EXISTS maint_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        preset TEXT,                            -- key of the recommended task it came from
        name TEXT NOT NULL,
        how TEXT NOT NULL DEFAULT '',
        every_hours REAL,                       -- print hours; NULL = not used
        every_jobs INTEGER,
        every_days INTEGER,
        last_done_at REAL NOT NULL,
        due_notified INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS maint_tasks_printer ON maint_tasks(printer_id);
    CREATE TABLE IF NOT EXISTS maint_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        task_id INTEGER REFERENCES maint_tasks(id) ON DELETE SET NULL,
        name TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        done_at REAL NOT NULL,
        hours_total REAL
    );
    CREATE INDEX IF NOT EXISTS maint_log_printer ON maint_log(printer_id, done_at);
    """,
    # automatic plate changers (app/plateswap): SwapMod, PlateCycler, 3D-Printomat, push-off, Klipper macros
    """
    CREATE TABLE IF NOT EXISTS plateswap_printers (
        printer_id INTEGER PRIMARY KEY REFERENCES printers(id) ON DELETE CASCADE,
        enabled INTEGER NOT NULL DEFAULT 1,
        device TEXT NOT NULL DEFAULT 'swapmod',
        method TEXT NOT NULL DEFAULT 'in_file',   -- in_file: swap code is in the print's end G-code; command: we send it
        command TEXT NOT NULL DEFAULT '',
        capacity INTEGER NOT NULL DEFAULT 0,      -- empty plates the changer holds; 0 = no limit (plate is reused)
        plates_left INTEGER NOT NULL DEFAULT 0,
        wait_s INTEGER NOT NULL DEFAULT 30,       -- pause after the swap before the next print may start
        swaps_total INTEGER NOT NULL DEFAULT 0,
        last_swap_at REAL,
        last_error TEXT,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS plateswap_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        printer_id INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        kind TEXT NOT NULL,                       -- swap | not_swapped | error | refill | empty
        data TEXT NOT NULL DEFAULT '{}'           -- JSON: job name, error text, plates ...
      );
    """,
    # login sessions (app/auth). Only a SHA-256 of each session token is stored.
    """
    CREATE TABLE IF NOT EXISTS auth_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token_hash TEXT NOT NULL UNIQUE,
        device TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '',
        remember INTEGER NOT NULL DEFAULT 1,
        created_at REAL NOT NULL,
        last_seen REAL NOT NULL,
        expires_at REAL NOT NULL
    );
    """,
    # 8: API keys for the open local API /api/v1 (app/publicapi); only a hash of each key is stored
    """
    CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        prefix TEXT NOT NULL,
        key_hash TEXT NOT NULL UNIQUE,
        scope TEXT NOT NULL DEFAULT 'read',  -- read | write
        created_at REAL NOT NULL,
        last_used_at REAL,
        last_ip TEXT NOT NULL DEFAULT ''
    );
    """,
    # 9: library search (app/queue/library.py): search text, filament types and colours per file, tags, subfolders
    """
    ALTER TABLE library_files ADD COLUMN search_text TEXT NOT NULL DEFAULT '';
    ALTER TABLE library_files ADD COLUMN filament_types TEXT NOT NULL DEFAULT '';  -- |PLA|PETG|
    ALTER TABLE library_files ADD COLUMN colors TEXT NOT NULL DEFAULT '';          -- |#FF0000|#00AE42|
    CREATE INDEX IF NOT EXISTS library_files_folder ON library_files(folder);
    CREATE TABLE IF NOT EXISTS library_tags (
        file_id INTEGER NOT NULL REFERENCES library_files(id) ON DELETE CASCADE,
        tag TEXT NOT NULL COLLATE NOCASE,
        PRIMARY KEY (file_id, tag)
    );
    CREATE INDEX IF NOT EXISTS library_tags_tag ON library_tags(tag);
    """,
    # 10: quotes, invoices and credit notes (app/business/sales.py). Prices are stored excl. VAT.
    """
    CREATE TABLE IF NOT EXISTS business_docs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,                    -- quote | invoice | credit
        number TEXT NOT NULL DEFAULT '',       -- empty for an invoice that is still a draft
        status TEXT NOT NULL DEFAULT 'draft',  -- quote: draft|sent|accepted|declined; invoice: draft|sent|paid|credited; credit: sent
        lang TEXT NOT NULL DEFAULT 'en',       -- language of the PDF
        title TEXT NOT NULL DEFAULT '',
        customer TEXT NOT NULL DEFAULT '',
        company TEXT NOT NULL DEFAULT '',
        vat_number TEXT NOT NULL DEFAULT '',
        address TEXT NOT NULL DEFAULT '',
        zip TEXT NOT NULL DEFAULT '',
        city TEXT NOT NULL DEFAULT '',
        country TEXT NOT NULL DEFAULT '',
        email TEXT NOT NULL DEFAULT '',
        phone TEXT NOT NULL DEFAULT '',
        reference TEXT NOT NULL DEFAULT '',
        intro TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        internal_note TEXT NOT NULL DEFAULT '',
        issue_date TEXT,
        due_date TEXT,                         -- quote: valid until; invoice: pay by
        vat_pct REAL NOT NULL DEFAULT 25,
        private INTEGER NOT NULL DEFAULT 0,    -- private customer: show prices incl. VAT
        discount_pct REAL NOT NULL DEFAULT 0,
        quote_id INTEGER REFERENCES business_docs(id) ON DELETE SET NULL,
        invoice_id INTEGER REFERENCES business_docs(id) ON DELETE SET NULL,
        order_id INTEGER REFERENCES business_orders(id) ON DELETE SET NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        sent_at REAL,
        decided_at REAL,
        paid_at REAL
    );
    CREATE INDEX IF NOT EXISTS business_docs_kind ON business_docs(kind, status);
    CREATE TABLE IF NOT EXISTS business_doc_lines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id INTEGER NOT NULL REFERENCES business_docs(id) ON DELETE CASCADE,
        pos INTEGER NOT NULL DEFAULT 0,
        description TEXT NOT NULL DEFAULT '',
        qty REAL NOT NULL DEFAULT 1,
        unit TEXT NOT NULL DEFAULT 'pcs',      -- pcs | hours | none
        unit_price REAL NOT NULL DEFAULT 0,    -- excl. VAT
        cost REAL,                             -- your cost per unit (never on the PDF)
        product_id INTEGER REFERENCES business_products(id) ON DELETE SET NULL,
        file_id INTEGER,
        calc TEXT NOT NULL DEFAULT ''          -- JSON: the calculator inputs, to open it again
    );
    """,    # 11: in-house production (app/inhouse): departments, colleagues who request parts, requests, spare parts, usage
    """
    CREATE TABLE IF NOT EXISTS inhouse_departments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        cost_centre TEXT NOT NULL DEFAULT '',
        budget_g REAL NOT NULL DEFAULT 0,       -- filament per month, 0 = no budget
        budget_h REAL NOT NULL DEFAULT 0,       -- print hours per month, 0 = no budget
        archived INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inhouse_people (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        login TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- e-mail, initials or a user name
        department_id INTEGER REFERENCES inhouse_departments(id) ON DELETE SET NULL,
        role TEXT NOT NULL DEFAULT 'requester',      -- requester | approver
        password_hash TEXT NOT NULL DEFAULT '',
        invite_hash TEXT NOT NULL DEFAULT '',
        invite_expires REAL,
        ntfy_topic TEXT NOT NULL DEFAULT '',
        active INTEGER NOT NULL DEFAULT 1,
        created_at REAL NOT NULL,
        last_seen REAL
    );
    CREATE TABLE IF NOT EXISTS inhouse_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token_hash TEXT NOT NULL UNIQUE,
        person_id INTEGER NOT NULL REFERENCES inhouse_people(id) ON DELETE CASCADE,
        created_at REAL NOT NULL,
        last_seen REAL NOT NULL,
        expires_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inhouse_parts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '',           -- where it is used, e.g. "Packing line 2"
        file_id INTEGER,                             -- library file (no FK: the library can be pruned)
        plate INTEGER NOT NULL DEFAULT 1,
        material TEXT NOT NULL DEFAULT '',
        default_qty INTEGER NOT NULL DEFAULT 1,
        department_id INTEGER REFERENCES inhouse_departments(id) ON DELETE SET NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        times_ordered INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inhouse_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        number INTEGER NOT NULL,
        token TEXT NOT NULL UNIQUE,                  -- for the QR label
        person_id INTEGER REFERENCES inhouse_people(id) ON DELETE SET NULL,
        requester TEXT NOT NULL DEFAULT '',          -- name kept when the person is removed
        department_id INTEGER REFERENCES inhouse_departments(id) ON DELETE SET NULL,
        cost_code TEXT NOT NULL DEFAULT '',
        project TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        qty INTEGER NOT NULL DEFAULT 1,
        done_qty INTEGER NOT NULL DEFAULT 0,
        needed_by TEXT,
        priority TEXT NOT NULL DEFAULT 'normal',     -- low | normal | high | urgent
        kind TEXT NOT NULL DEFAULT 'print',          -- print | design ("we have a problem, can you make something?") | file (their own model or a link)
        personal INTEGER NOT NULL DEFAULT 0,         -- "Non-production" (Christmas decorations ...), counted apart from work
        link TEXT NOT NULL DEFAULT '',               -- file: MakerWorld, Printables, Thingiverse ... link
        colour TEXT NOT NULL DEFAULT '',
        failed_qty INTEGER NOT NULL DEFAULT 0,       -- misprints (failed, stopped, or found bad when checked)
        status TEXT NOT NULL DEFAULT 'new',          -- new question [visit designing prototype] approved queued printing printed ready collected rejected cancelled
        location TEXT NOT NULL DEFAULT '',           -- design: where the problem is ("Packing line 2")
        visit_kind TEXT NOT NULL DEFAULT '',         -- design: visit (we come and measure) | dropoff (bring the part to us)
        visit_at TEXT,                               -- design: planned date/time, "YYYY-MM-DDTHH:MM"
        part_id INTEGER REFERENCES inhouse_parts(id) ON DELETE SET NULL,
        file_id INTEGER,
        plate INTEGER NOT NULL DEFAULT 1,
        material TEXT NOT NULL DEFAULT '',
        grams REAL NOT NULL DEFAULT 0,
        seconds REAL NOT NULL DEFAULT 0,
        decided_by TEXT NOT NULL DEFAULT '',
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        decided_at REAL,
        ready_at REAL,
        collected_at REAL
    );
    CREATE INDEX IF NOT EXISTS inhouse_requests_status ON inhouse_requests(status);
    CREATE INDEX IF NOT EXISTS inhouse_requests_person ON inhouse_requests(person_id);
    CREATE TABLE IF NOT EXISTS inhouse_buy_items (   -- design: things to buy (screws, magnets, bearings ...)
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id INTEGER NOT NULL REFERENCES inhouse_requests(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        qty REAL NOT NULL DEFAULT 1,
        link TEXT NOT NULL DEFAULT '',
        done INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inhouse_attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id INTEGER NOT NULL REFERENCES inhouse_requests(id) ON DELETE CASCADE,
        filename TEXT NOT NULL,
        stored TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        internal INTEGER NOT NULL DEFAULT 0,        -- print room only (measurements, CAD)
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS inhouse_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id INTEGER NOT NULL REFERENCES inhouse_requests(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        who TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL,                          -- status | message | note (note = print room only)
        status TEXT,
        text TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS inhouse_events_request ON inhouse_events(request_id, at);
    CREATE TABLE IF NOT EXISTS inhouse_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        request_id INTEGER REFERENCES inhouse_requests(id) ON DELETE SET NULL,
        department_id INTEGER REFERENCES inhouse_departments(id) ON DELETE SET NULL,
        cost_code TEXT NOT NULL DEFAULT '',
        project TEXT NOT NULL DEFAULT '',
        at REAL NOT NULL,
        grams REAL NOT NULL DEFAULT 0,
        seconds REAL NOT NULL DEFAULT 0,
        parts INTEGER NOT NULL DEFAULT 0,
        personal INTEGER NOT NULL DEFAULT 0,
        outcome TEXT NOT NULL DEFAULT 'success'      -- success | failed | cancelled | manual | misprint (found bad when checked)
    );
    CREATE INDEX IF NOT EXISTS inhouse_usage_at ON inhouse_usage(at);
    """,
    """
    -- 12: e-mail notifications (app/mailer): outbox for bundled mails and daily summaries, colleagues' mail choice
    CREATE TABLE IF NOT EXISTS mail_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        channel_id INTEGER NOT NULL REFERENCES notify_channels(id) ON DELETE CASCADE,
        event TEXT NOT NULL DEFAULT '',
        printer_id INTEGER,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        url TEXT,
        urgent INTEGER NOT NULL DEFAULT 0,
        digest INTEGER NOT NULL DEFAULT 0,       -- waits for the person's daily summary
        created_at REAL NOT NULL,
        send_after REAL NOT NULL,
        tries INTEGER NOT NULL DEFAULT 0,
        sent_at REAL                             -- NULL = waiting, -1 = gave up
    );
    CREATE INDEX IF NOT EXISTS mail_outbox_wait ON mail_outbox(sent_at, channel_id);
    CREATE TABLE IF NOT EXISTS mail_colleague_prefs (
        person_id INTEGER PRIMARY KEY REFERENCES inhouse_people(id) ON DELETE CASCADE,
        mail_off INTEGER NOT NULL DEFAULT 0
    );
    """,    # 13: colleagues sign up on the request page themselves; the print room approves the account
    """
    ALTER TABLE inhouse_people ADD COLUMN email TEXT NOT NULL DEFAULT '';
    ALTER TABLE inhouse_people ADD COLUMN approval TEXT NOT NULL DEFAULT 'approved';  -- pending | approved | rejected
    ALTER TABLE inhouse_people ADD COLUMN signup_note TEXT NOT NULL DEFAULT '';       -- what they wrote when signing up
    ALTER TABLE inhouse_people ADD COLUMN decided_at REAL;
    CREATE INDEX IF NOT EXISTS inhouse_people_approval ON inhouse_people(approval);
    """,    # 14: filament catalog (makers + filament types), places, own fields, lot numbers, first/last used
    """
    CREATE TABLE IF NOT EXISTS filament_vendors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        empty_spool_g REAL,                      -- default empty spool weight for this maker
        note TEXT NOT NULL DEFAULT '',
        external_id TEXT,
        extra TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS filament_products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vendor_id INTEGER REFERENCES filament_vendors(id) ON DELETE SET NULL,
        name TEXT NOT NULL DEFAULT '',           -- e.g. "PLA Basic Jade White"
        material TEXT NOT NULL,
        color_name TEXT NOT NULL DEFAULT '',
        color_hex TEXT NOT NULL DEFAULT '#888888',
        color_hexes TEXT NOT NULL DEFAULT '',    -- multi-colour: "#aa0000,#00aa00"
        multi_color TEXT NOT NULL DEFAULT '',    -- coaxial | longitudinal
        density REAL,
        diameter REAL NOT NULL DEFAULT 1.75,
        net_weight_g REAL NOT NULL DEFAULT 1000,
        empty_spool_g REAL,
        price REAL NOT NULL DEFAULT 0,
        extruder_temp INTEGER,
        bed_temp INTEGER,
        article_nr TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT '',
        external_id TEXT,
        extra TEXT NOT NULL DEFAULT '{}',
        created_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS filament_products_vendor ON filament_products(vendor_id);
    CREATE TABLE IF NOT EXISTS filament_locations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        position INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE filament_spools ADD COLUMN filament_id INTEGER REFERENCES filament_products(id) ON DELETE SET NULL;
    ALTER TABLE filament_spools ADD COLUMN color_hexes TEXT NOT NULL DEFAULT '';
    ALTER TABLE filament_spools ADD COLUMN lot_nr TEXT NOT NULL DEFAULT '';
    ALTER TABLE filament_spools ADD COLUMN extra TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE filament_spools ADD COLUMN first_used_at REAL;
    ALTER TABLE filament_spools ADD COLUMN last_used_at REAL;
    CREATE INDEX IF NOT EXISTS filament_spools_filament ON filament_spools(filament_id);
    CREATE INDEX IF NOT EXISTS filament_usage_spool ON filament_usage(spool_id);
    """,
    # 15: more people with their own login next to the owner (app/auth/users.py); a session knows whose it is
    """
    CREATE TABLE IF NOT EXISTS auth_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password TEXT NOT NULL,                  -- scrypt hash, as the owner's
        role TEXT NOT NULL DEFAULT 'viewer',     -- owner | operator | viewer
        created_at REAL NOT NULL,
        last_login REAL
    );
    ALTER TABLE auth_sessions ADD COLUMN user_id INTEGER REFERENCES auth_users(id) ON DELETE CASCADE;
    """,
    # 16: statistics: when the plate was cleared after a print, to show how long finished printers waited
    """
    ALTER TABLE stats_job_notes ADD COLUMN cleared_at REAL;
    """,
    # 17: e-mail: which print a message is about, so the mail can show its facts (file, time, filament, what's next)
    """
    ALTER TABLE mail_outbox ADD COLUMN job_id INTEGER;
    """,
]


# Printer config keys that are secrets: encrypted in the database (see vault.py) and masked in API responses.
# Every adapter's ``secret_keys`` must be listed here (tests/test_security.py checks it).
PRINTER_SECRETS = {"access_code", "password", "api_key"}


class Database:
    def __init__(self, path: Path | str, vault: Vault | None = None):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.vault = vault or (Vault.ephemeral() if self.path == ":memory:" else Vault.for_data_dir(Path(self.path).parent))
        self.unreadable: set[int] = set()  # printers whose stored code could not be decrypted (key file lost)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.lock = threading.Lock()
        self._migrate()
        self._seal_plain_secrets()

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

    # ---- secrets -----------------------------------------------------
    def seal(self, config: dict, keys) -> dict:
        """Encrypt the secret values of a config dict (before it is stored)."""
        return {k: (self.vault.encrypt(v) if k in keys and isinstance(v, str) else v) for k, v in config.items()}

    def unseal(self, config: dict, keys, on_error=None) -> dict:
        """Decrypt the secret values of a stored config dict. An unreadable value becomes ""."""
        out = dict(config)
        for k in keys:
            v = out.get(k)
            if isinstance(v, str) and is_encrypted(v):
                try:
                    out[k] = self.vault.decrypt(v)
                except VaultError:
                    out[k] = ""
                    if on_error:
                        on_error()
        return out

    def _seal_plain_secrets(self):
        """Encrypt codes stored by older versions (in plain text)."""
        for r in self.query("SELECT id, config FROM printers"):
            cfg = json.loads(r["config"])
            if any(k in PRINTER_SECRETS and isinstance(v, str) and v and not is_encrypted(v) for k, v in cfg.items()):
                self.execute("UPDATE printers SET config = ? WHERE id = ?",
                             (json.dumps(self.seal(cfg, PRINTER_SECRETS)), r["id"]))

    def secrets_status(self) -> dict:
        stored = locked = 0
        for r in self.query("SELECT id, config FROM printers"):
            cfg = json.loads(r["config"])
            for k, v in cfg.items():
                if k in PRINTER_SECRETS and v:
                    stored += 1
                    if is_encrypted(v):
                        try:
                            self.vault.decrypt(v)
                        except VaultError:
                            locked += 1
        return {"encrypted": True, "stored": stored, "unreadable": locked,
                "key_file": str(self.vault.path) if self.vault.path else None}

    def _printer_row(self, r: dict) -> dict:
        r["config"] = self.unseal(json.loads(r["config"]), PRINTER_SECRETS, on_error=lambda: self.unreadable.add(r["id"]))
        return r

    # ---- printers ----------------------------------------------------
    def list_printers(self) -> list[dict]:
        return [self._printer_row(r) for r in self.query("SELECT * FROM printers ORDER BY group_name, position, name")]

    def get_printer(self, pid: int) -> dict | None:
        r = self.one("SELECT * FROM printers WHERE id = ?", (pid,))
        return self._printer_row(r) if r else None

    def add_printer(self, name, kind, group_name="", position=0, model="", config=None) -> int:
        return self.execute(
            "INSERT INTO printers (name, kind, group_name, position, model, config, created_at) VALUES (?,?,?,?,?,?,?)",
            (name, kind, group_name, position, model, json.dumps(self.seal(config or {}, PRINTER_SECRETS)), time.time()),
        )

    def update_printer(self, pid: int, **fields):
        if "config" in fields:
            fields["config"] = json.dumps(self.seal(fields["config"], PRINTER_SECRETS))
            self.unreadable.discard(pid)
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

    def start_job(self, printer_id: int, name: str | None, started_at: float | None = None) -> int:
        return self.execute("INSERT INTO print_jobs (printer_id, name, started_at) VALUES (?,?,?)",
                            (printer_id, name, started_at or time.time()))

    def set_job_start(self, job_id: int, started_at: float):
        self.execute("UPDATE print_jobs SET started_at = ? WHERE id = ?", (started_at, job_id))

    def end_job(self, job_id: int, outcome: str, elapsed_s: float | None = None, at: float | None = None):
        """Close a print. elapsed_s is the printer's own print time; when given, the start is set from it.
        at: when it ended, if not now (a print that ended while the printer was out of sight)."""
        now = at or time.time()
        if elapsed_s and elapsed_s > 0:
            self.execute("UPDATE print_jobs SET started_at = ?, ended_at = ?, outcome = ? WHERE id = ?",
                         (now - elapsed_s, now, outcome, job_id))
        else:
            self.execute("UPDATE print_jobs SET ended_at = ?, outcome = ? WHERE id = ?", (now, outcome, job_id))

    def history(self, limit=100, printer_id: int | None = None) -> list[dict]:
        where, params = "", []
        if printer_id is not None:
            where, params = "WHERE j.printer_id = ?", [printer_id]
        return self.query(
            f"SELECT j.*, p.name AS printer_name FROM print_jobs j JOIN printers p ON p.id = j.printer_id "
            f"{where} ORDER BY j.started_at DESC LIMIT ?", (*params, limit))

