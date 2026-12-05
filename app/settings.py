"""App settings, user profile (hobby / business / farm) and switchable modules.

Feature packages declare themselves with ``register_module`` (or update the
pre-declared entry below) and check ``is_enabled(db, "<id>")`` where needed.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .db import Database

PROFILES = ("hobby", "business", "farm")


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
register_module(Module("queue", "Printkø", "Læg print i kø, og send dem automatisk til næste ledige printer.",
                       ("hobby", "business", "farm"), order=10, icon="layers", ready=True))
register_module(Module("filament", "Filament", "Hold styr på dine ruller, farver, tørring og hvad hvert print koster.",
                       ("hobby", "business", "farm"), ready=True, order=20, icon="spool"))
register_module(Module("rounds", "Runder og pladeskift", "Planlæg faste runder, hvor du tømmer plader, så printerne aldrig står stille.",
                       ("farm",), order=30, icon="clock", ready=True))
register_module(Module("business", "Forretning", "Produkter, produktionsserier, lager, ordrer og forsendelse.",
                       ("business", "farm"), order=40, icon="box"))


DEFAULTS = {
    "setup.done": False,
    "profile": "hobby",
    "farm_name": "",
    "printer_count": 1,
    "language": "en",       # app-wide language (notifications, new browsers); each browser can pick its own
}


class Settings:
    def __init__(self, db: Database):
        self.db = db

    def all(self) -> dict:
        out = dict(DEFAULTS)
        for r in self.db.query("SELECT key, value FROM settings"):
            out[r["key"]] = json.loads(r["value"])
        for mid, m in MODULES.items():
            out.setdefault(f"modules.{mid}", out["profile"] in m.default_for)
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
        for k, v in values.items():
            self.set(k, v)

    def module_enabled(self, module_id: str) -> bool:
        return bool(self.all().get(f"modules.{module_id}", False))

    def modules(self) -> list[dict]:
        s = self.all()
        return [{**asdict(m), "default_for": list(m.default_for), "enabled": bool(s.get(f"modules.{m.id}"))}
                for m in sorted(MODULES.values(), key=lambda m: m.order)]


def is_enabled(db: Database, module_id: str) -> bool:
    return Settings(db).module_enabled(module_id)
