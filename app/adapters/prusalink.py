"""Prusa printers with PrusaLink built in (MK4/MK4S, MK3.9, XL, MINI/MINI+, CORE One) or on a Raspberry Pi (MK3S).

API: /api/v1/... with HTTP digest auth. User is "maker" by default; the password is
shown on the printer under Settings → Network → PrusaLink. Older PrusaLink on a
Raspberry Pi can use an API key instead (X-Api-Key).
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import httpx

from ..models import AdapterError, PrinterState, Status
from .polling import PollingAdapter
from ..i18n import tr

STATES = {
    "IDLE": Status.IDLE,
    "READY": Status.IDLE,
    "BUSY": Status.PREPARING,
    "PRINTING": Status.PRINTING,
    "PAUSED": Status.PAUSED,
    "FINISHED": Status.FINISHED,
    "STOPPED": Status.FAILED,
    "ERROR": Status.ERROR,
    "ATTENTION": Status.PAUSED,  # printer waits for the user (e.g. filament runout)
}


def parse_status(status: dict, job: dict | None = None) -> PrinterState:
    pr = status.get("printer") or {}
    st = STATES.get(str(pr.get("state", "")).upper(), Status.IDLE)
    js = status.get("job") or {}
    active = st in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    name = None
    f = (job or {}).get("file") or {}
    if f:
        name = Path(f.get("display_name") or f.get("name") or "").stem or None
    error = None
    if str(pr.get("state", "")).upper() == "ATTENTION":
        error = tr("The printer is waiting for you (see the printer's screen)")
    elif st == Status.ERROR:
        error = tr("The printer reports an error (see the printer's screen)")
    return PrinterState(
        status=st,
        progress=js.get("progress") if js else None,
        remaining_s=js.get("time_remaining") if active and js else None,
        elapsed_s=js.get("time_printing") if active and js else None,
        job_name=name,
        nozzle_temp=pr.get("temp_nozzle"),
        nozzle_target=pr.get("target_nozzle"),
        bed_temp=pr.get("temp_bed"),
        bed_target=pr.get("target_bed"),
        error=error,
        extra={"job_id": js.get("id")} if js.get("id") is not None else {},
    )


class PrusaLinkAdapter(PollingAdapter):
    kind = "prusalink"
    accepts = (".bgcode", ".gcode")
    secret_keys = ("password", "api_key")

    def headers(self):
        key = self.config.get("api_key")
        return {"X-Api-Key": key} if key else {}

    def auth(self):
        if self.config.get("password"):
            return httpx.DigestAuth(self.config.get("username") or "maker", self.config["password"])
        return None

    async def poll(self):
        status = (await self.request("GET", "/api/v1/status")).json()
        job = None
        if (status.get("job") or {}).get("id") is not None:
            try:
                job = (await self.request("GET", "/api/v1/job")).json()
            except AdapterError:
                job = None
        return parse_status(status, job)

    def _job_id(self):
        jid = self.state.extra.get("job_id")
        if jid is None:
            raise AdapterError(tr("No print is running"))
        return jid

    async def pause(self):
        await self.request("PUT", f"/api/v1/job/{self._job_id()}/pause")

    async def resume(self):
        await self.request("PUT", f"/api/v1/job/{self._job_id()}/resume")

    async def cancel(self):
        await self.request("DELETE", f"/api/v1/job/{self._job_id()}")

    async def _storage(self) -> str:
        try:
            data = (await self.request("GET", "/api/v1/storage")).json()
            for s in data.get("storage_list") or []:
                if s.get("available") and not s.get("read_only"):
                    return (s.get("path") or "/usb").strip("/")
        except AdapterError:
            pass
        return "usb"

    async def start_print(self, path, filename, options):
        storage = await self._storage()
        with open(path, "rb") as fh:
            data = fh.read()
        await self.request("PUT", f"/api/v1/files/{storage}/{quote(filename)}", content=data, timeout=600,
                           headers={"Content-Type": "application/octet-stream", "Print-After-Upload": "?1", "Overwrite": "?1"})

    # Prusa's own firmware (.bbf) goes on the USB stick; the printer offers it on the next restart.
    firmware_method = "storage"

    async def firmware(self):
        fw = ""
        for path in ("/api/version", "/api/v1/info"):
            try:
                d = (await self.request("GET", path)).json()
            except (AdapterError, ValueError):
                continue
            fw = str(d.get("firmware") or d.get("firmware_version") or "")
            if fw:
                break
        if not fw:
            return {"components": [], "busy": False}
        return {"components": [{"id": "firmware", "name": "Printer", "version": fw.split("+")[0], "latest": None,
                                "update": None, "can_install": False, "note": ""}], "busy": False}

    async def put_firmware_file(self, path, filename):
        if self.state.status in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("The printer is busy"))
        storage = await self._storage()
        with open(path, "rb") as fh:
            data = fh.read()
        await self.request("PUT", f"/api/v1/files/{storage}/{quote(filename)}", content=data, timeout=900,
                           headers={"Content-Type": "application/octet-stream", "Overwrite": "?1"})
        return "usb"

    async def describe(self):
        try:
            info = (await self.request("GET", "/api/v1/info")).json()
            return {"name": info.get("hostname") or info.get("name") or "", "serial": info.get("serial") or ""}
        except (AdapterError, ValueError):
            return {}
