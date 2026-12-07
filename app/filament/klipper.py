"""Tell Klipper which spool is in the printer, when Klipper's Moonraker uses this app as its Spoolman.

Then Mainsail/Fluidd/KlipperScreen show the spool, and Moonraker reports the filament it pushes
through as it prints (PUT /spool/<id>/use), so the weight is exact and live. Only done when
Moonraker's [spoolman] server points at our /spoolman/<key> address, so spool numbers of a real
Spoolman are never mixed up with ours.
"""
from __future__ import annotations

import logging

from .spoolman_api import KEY_PREFIX

log = logging.getLogger(__name__)


async def linked(manager, pid: int) -> bool:
    rt = getattr(manager, "printers", {}).get(pid)
    if rt is None or rt.row.get("kind") != "moonraker" or not hasattr(rt.adapter, "request"):
        return False
    try:
        r = await rt.adapter.request("GET", "/server/config")
        server = (((r.json().get("result") or {}).get("config") or {}).get("spoolman") or {}).get("server") or ""
    except Exception:  # noqa: BLE001
        return False
    return KEY_PREFIX in server


async def set_active_spool(manager, pid: int, spool_id: int | None) -> bool:
    if not await linked(manager, pid):
        return False
    rt = manager.printers[pid]
    try:
        await rt.adapter.request("POST", "/server/spoolman/spool_id", json={"spool_id": spool_id})
        return True
    except Exception as e:  # noqa: BLE001
        log.info("could not set the active spool in Klipper: %s", e)
        return False
