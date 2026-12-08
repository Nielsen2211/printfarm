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
        elapsed_s=int(ps.get("total_duration") or duration) if status in (Status.PRINTING, Status.PAUSED) and (ps.get("total_duration") or duration) else None,
        job_name=Path(ps["filename"]).stem if ps.get("filename") else None,
        layer=info.get("current_layer"),
        total_layers=info.get("total_layer"),
        nozzle_temp=ext.get("temperature"),
        nozzle_target=ext.get("target"),
        bed_temp=bed.get("temperature"),
        bed_target=bed.get("target"),
        error=ps.get("message") or None if status == Status.ERROR else None,
    )


# Names Moonraker's update manager uses, shown in plain words.
UPDATE_NAMES = {"klipper": "Klipper", "moonraker": "Moonraker", "mainsail": "Mainsail", "fluidd": "Fluidd",
                "crowsnest": "Crowsnest", "KlipperScreen": "KlipperScreen", "moonraker-obico": "Obico",
                "system": "System packages"}


def _ver(v) -> str:
    return str(v or "").strip()


def parse_update_status(r: dict) -> dict:
    """``/machine/update/status`` → firmware components (see PrinterAdapter.firmware)."""
    comps = []
    for name, info in (r.get("version_info") or {}).items():
        if not isinstance(info, dict):
            continue
        label = UPDATE_NAMES.get(name, name)
        if info.get("configured_type") == "system" or name == "system":
            n = int(info.get("package_count") or 0)
            comps.append({"id": name, "name": label, "version": "", "latest": None, "update": n > 0,
                          "can_install": n > 0, "note": f"{n} packages" if n else "", "packages": n})
            continue
        cur, new = _ver(info.get("version")), _ver(info.get("remote_version"))
        behind = int(info.get("commits_behind_count") or len(info.get("commits_behind") or []) or 0)
        broken = info.get("is_valid") is False or bool(info.get("corrupt"))
        dirty = bool(info.get("is_dirty"))
        update = (behind > 0 or (bool(new) and new not in ("?", cur))) and not broken
        note = "broken" if broken else ("changed" if dirty else "")
        comps.append({"id": name, "name": label, "version": cur, "latest": new or None, "update": update,
                      "can_install": update and not dirty, "note": note})
    order = list(UPDATE_NAMES)
    comps.sort(key=lambda c: (order.index(c["id"]) if c["id"] in order else 50, c["name"].lower()))
    return {"components": comps, "busy": bool(r.get("busy"))}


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

    firmware_method = "printfarm"
    firmware_checks_online = True

    async def firmware(self):
        try:
            r = (await self.request("GET", "/machine/update/status")).json()["result"]
        except (KeyError, ValueError) as e:
            raise AdapterError("Unexpected answer from Moonraker") from e
        return parse_update_status(r)

    async def refresh_firmware(self):
        # 503 while printing or busy: then the last known status is used.
        await self.request("POST", "/machine/update/refresh", timeout=120)

    async def update_firmware(self, ids):
        # Moonraker answers when the update is done. Updating Moonraker itself restarts it, so the answer
        # may never come: the firmware service then waits for the printer to come back.
        for name in ids:
            try:
                await self.request("POST", "/machine/update/upgrade", params={"name": name}, timeout=1800)
            except AdapterError as e:
                if "404" in str(e):  # Moonraker older than API 1.5 (2023): the old per-part endpoints
                    path = {"klipper": "/machine/update/klipper", "moonraker": "/machine/update/moonraker",
                            "system": "/machine/update/system"}.get(name)
                    if path:
                        await self.request("POST", path, timeout=1800)
                    else:
                        await self.request("POST", "/machine/update/client", params={"name": name}, timeout=1800)
                elif name == "moonraker":
                    return  # it restarted itself in the middle of answering
                else:
                    raise

    async def describe(self):
        try:
            info = (await self.request("GET", "/printer/info")).json()["result"]
            return {"name": info.get("hostname") or ""}
        except (AdapterError, ValueError, KeyError):
            return {}
