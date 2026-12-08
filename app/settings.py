"""App settings, user profile (hobby / business / farm / inhouse) and switchable modules.

Feature packages declare themselves with ``register_module`` (or update the
pre-declared entry below) and check ``is_enabled(db, "<id>")`` where needed.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass

from . import currency
from .db import Database

PROFILES = ("hobby", "business", "farm", "inhouse")  # inhouse: a company printing parts for itself


@dataclass
class Module:
    id: str
    name: str          # Danish, shown in the setup wizard and settings
    description: str   # Danish, one sentence
    default_for: tuple[str, ...] = ()   # profiles where it is switched on by default
    ready: bool = False                 # False = shown as "kommer snart" until the feature lands
    order: int = 100
    icon: str = "box"                   # icon name from static/ui.js


MODULES: dict[str, Module] = {}


def register_module(m: Module) -> Module:
    """Add or replace a module. A feature package calls this with ready=True when it lands."""
    MODULES[m.id] = m
    return m


# Pre-declared so the setup wizard can offer them already. Feature threads flip ready=True.
register_module(Module("queue", "Print queue", "Queue prints and send them automatically to the next free printer.",
                       ("hobby", "business", "farm", "inhouse"), order=10, icon="layers", ready=True))
register_module(Module("filament", "Filament", "Keep track of your spools, colours, drying and what each print costs.",
                       ("hobby", "business", "farm", "inhouse"), ready=True, order=20, icon="spool"))
register_module(Module("rounds", "Rounds and plate changes", "Plan set rounds where you clear plates, so the printers never stand idle.",
                       ("farm",), order=30, icon="clock", ready=True))
register_module(Module("business", "Business", "Products, production runs, stock, orders and shipping.",
                       ("business", "farm"), order=40, icon="box"))


DEFAULTS = {
    "setup.done": False,
    "profile": "hobby",
    "farm_name": "",
    "printer_count": 1,
    "language": "en",       # app-wide language (notifications, new browsers); each browser can pick its own
}


# Settings that only their own API may read or change (password hash, HTTPS files): never in /api/settings.
PROTECTED = ("auth.", "https.", "mail.", "slicer.", "models.")


class Settings:
    def __init__(self, db: Database):
        self.db = db

    def all(self) -> dict:
        out = dict(DEFAULTS)
        for r in self.db.query("SELECT key, value FROM settings"):
            if not r["key"].startswith(PROTECTED):
                out[r["key"]] = json.loads(r["value"])
        for mid, m in MODULES.items():
            out.setdefault(f"modules.{mid}", out["profile"] in m.default_for)
        # Demo printers are a developer/test tool, hidden from normal users.
        # Turn on with `python run.py --demo`, SPOOLMILL_DEMO=1, or the setting dev.demo.
        out.setdefault("dev.demo", os.environ.get("SPOOLMILL_DEMO", "") not in ("", "0"))
        # one currency for every price in the app (app/currency.py); "kr" for installs from before it was picked
        out["currency"], out["currency_symbol"] = currency.code(self.db), currency.symbol(self.db)
        out["currency_set"] = self.db.one("SELECT 1 FROM settings WHERE key = 'currency'") is not None
        return out

    def get(self, key, default=None):
        r = self.db.one("SELECT value FROM settings WHERE key = ?", (key,))
        if r:
            return json.loads(r["value"])
        return DEFAULTS.get(key, default)

    def set(self, key: str, value) -> None:
        self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))

    def update(self, values: dict) -> None:
        """Change settings from the generic settings API (protected keys are ignored)."""
        for k, v in values.items():
            if k in ("currency_symbol", "currency_set"):
                continue
            if k == "currency":
                currency.set_code(self.db, v)
            elif not k.startswith(PROTECTED):
                self.set(k, v)

    def module_enabled(self, module_id: str) -> bool:
        return bool(self.all().get(f"modules.{module_id}", False))

    def modules(self) -> list[dict]:
        s = self.all()
        return [{**asdict(m), "default_for": list(m.default_for), "enabled": bool(s.get(f"modules.{m.id}"))}
                for m in sorted(MODULES.values(), key=lambda m: m.order)]


def is_enabled(db: Database, module_id: str) -> bool:
    return Settings(db).module_enabled(module_id)
