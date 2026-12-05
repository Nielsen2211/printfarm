"""Klipper printers through the Moonraker API (Mainsail/Fluidd, Creality K1 rooted, Voron, ...)."""
from __future__ import annotations

from pathlib import Path

from ..models import AdapterError, PrinterState, Status
from .polling import PollingAdapter

STATES = {
    "standby": Status.IDLE,
    "printing": Status.PRINTING,
    "paused": Status.PAUSED,
    "complete": Status.FINISHED,
    "cancelled": Status.FAILED,
    "error": Status.ERROR,
}

QUERY = "/printer/objects/query?webhooks&print_stats&display_status&virtual_sdcard&extruder&heater_bed"


def parse_status(s: dict) -> PrinterState:
    webhooks = s.get("webhooks") or {}
    if webhooks.get("state") not in (None, "ready"):
        return PrinterState(status=Status.ERROR, error=webhooks.get("state_message") or f"Klipper: {webhooks.get('state')}")
    ps = s.get("print_stats") or {}
    status = STATES.get(ps.get("state", "standby"), Status.IDLE)
    progress = (s.get("display_status") or {}).get("progress")
    if not progress:
        progress = (s.get("virtual_sdcard") or {}).get("progress")
    remaining = None
    duration = ps.get("print_duration") or 0
    if status in (Status.PRINTING, Status.PAUSED) and progress and progress > 0.01 and duration:
        remaining = int(duration / progress - duration)
    info = ps.get("info") or {}
    ext = s.get("extruder") or {}
    bed = s.get("heater_bed") or {}
    return PrinterState(
        status=status,
        progress=round(progress * 100, 1) if progress is not None else None,
        remaining_s=remaining,
        job_name=Path(ps["filename"]).stem if ps.get("filename") else None,
        layer=info.get("current_layer"),
        total_layers=info.get("total_layer"),
        nozzle_temp=ext.get("temperature"),
        nozzle_target=ext.get("target"),
        bed_temp=bed.get("temperature"),
        bed_target=bed.get("target"),
        error=ps.get("message") or None if status == Status.ERROR else None,
    )


class MoonrakerAdapter(PollingAdapter):
    kind = "moonraker"
    default_port = 7125
    accepts = (".gcode",)
    capabilities = PollingAdapter.capabilities | {"gcode"}
    secret_keys = ("api_key",)

    def headers(self):
        key = self.config.get("api_key")
        return {"X-Api-Key": key} if key else {}

    async def poll(self):
        r = await self.request("GET", QUERY)
        return parse_status(r.json()["result"]["status"])

    async def pause(self):
        await self.request("POST", "/printer/print/pause")

    async def resume(self):
        await self.request("POST", "/printer/print/resume")

    async def cancel(self):
        await self.request("POST", "/printer/print/cancel")

    async def start_print(self, path, filename, options):
        with open(path, "rb") as fh:
            await self.request("POST", "/server/files/upload", files={"file": (filename, fh)},
                               data={"print": "true"}, timeout=300)

    async def send_gcode(self, script):
        # Moonraker answers when the script (e.g. a plate-swap macro) has finished running.
        await self.request("POST", "/printer/gcode/script", json={"script": script}, timeout=900)

    async def describe(self):
        try:
            info = (await self.request("GET", "/printer/info")).json()["result"]
            return {"name": info.get("hostname") or ""}
        except (AdapterError, ValueError, KeyError):
            return {}
