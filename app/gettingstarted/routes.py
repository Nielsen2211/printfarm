"""/api/gettingstarted: the "Get started" checklist on the dashboard.

Steps: add your printer, add your filament (only with the filament module), send your first print, open PrintFarm
on your phone. Optional extras, not counted: reach PrintFarm away from home (Tailscale / Cloudflare public link)
and phone messages. A step that was done once stays done (deleting the printer later does not bring the list back).
"Open on your phone" ticks itself the first time a phone asks for this list. The owner can hide the list.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..i18n import add_translations, tr
from ..prefs import Prefs
from ..settings import Settings

add_translations("da", {"Unknown step": "Ukendt trin"})

STEPS = ("printer", "filament", "print", "phone")
OPTIONAL = ("remote", "notify")
_PHONE = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)


class StepIn(BaseModel):
    done: bool = True


def create_router(app, db, manager) -> APIRouter:
    prefs = Prefs(db, "gettingstarted", {"done": [], "hidden": False})
    settings = Settings(db)
    r = APIRouter(prefix="/api/gettingstarted")

    def real_printers() -> list[int]:
        return [row["id"] for row in db.query("SELECT id FROM printers WHERE kind != 'simulator'")]

    def checks() -> dict[str, bool]:
        real = real_printers()
        out = {"printer": bool(real), "filament": False, "print": False, "phone": False}
        link = getattr(app.state, "publiclink", None)
        out["remote"] = getattr(link, "phase", "off") == "on"
        out["notify"] = bool(db.one("SELECT 1 AS x FROM notify_channels LIMIT 1"))
        if settings.module_enabled("filament"):
            out["filament"] = bool(db.one("SELECT 1 AS x FROM filament_spools LIMIT 1"))
        if real:
            q = ",".join("?" * len(real))
            out["print"] = bool(db.one(f"SELECT 1 AS x FROM print_jobs WHERE printer_id IN ({q}) "
                                       f"AND outcome = 'success' LIMIT 1", tuple(real)))
        return out

    def state(request: Request | None = None) -> dict:
        done = set(prefs.get("done") or [])
        now = {k for k, v in checks().items() if v}
        if request is not None and _PHONE.search(request.headers.get("user-agent", "")):
            now.add("phone")
        if now - done:
            done |= now
            prefs.update({"done": sorted(done)})
        steps = [s for s in STEPS if s != "filament" or settings.module_enabled("filament")]
        demo = bool(db.one("SELECT 1 AS x FROM printers WHERE kind = 'simulator' LIMIT 1"))
        ln = getattr(app.state, "localname", None)
        pn = getattr(app.state, "printernet", None)
        return {
            "hidden": bool(prefs.get("hidden")),
            "complete": all(s in done for s in steps),
            "steps": [{"id": s, "done": s in done} for s in steps],
            "optional": [{"id": s, "done": s in done} for s in OPTIONAL],
            "demo": demo and "printer" not in done,
            "local_url": (ln.state().get("url") if ln else None),
            "printer_network": pn.hint() if pn else {"available": False, "on": False},
        }

    @r.get("")
    def get_state(request: Request):
        return state(request)

    @r.put("/steps/{step}")
    def set_step(step: str, body: StepIn):
        if step not in STEPS + OPTIONAL:
            raise HTTPException(404, tr("Unknown step"))
        done = set(prefs.get("done") or [])
        (done.add if body.done else done.discard)(step)
        prefs.update({"done": sorted(done)})
        return state()

    @r.put("/hidden")
    def set_hidden(body: StepIn):
        prefs.update({"hidden": body.done})
        return state()

    return r
