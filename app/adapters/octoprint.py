"""Printers controlled by OctoPrint (most Marlin printers over USB)."""
from __future__ import annotations

from pathlib import Path

from ..models import PrinterState, Status
from .polling import PollingAdapter


def parse(job: dict, printer: dict | None) -> PrinterState:
    text = (job.get("state") or "").lower()
    prog = job.get("progress") or {}
    completion = prog.get("completion")
    name = ((job.get("job") or {}).get("file") or {}).get("name")
    if text.startswith("offline after error") or text.startswith("error"):
        status = Status.ERROR
    elif text.startswith("offline") or text.startswith("closed") or text.startswith("detecting") or text.startswith("connecting"):
        status = Status.OFFLINE
    elif text.startswith("printing") or text.startswith("starting") or text.startswith("cancelling") or text.startswith("finishing"):
        status = Status.PRINTING
    elif text.startswith("paus") or text.startswith("resuming"):
        status = Status.PAUSED
    elif name and completion is not None and completion >= 99.9:
        status = Status.FINISHED
    else:
        status = Status.IDLE
    temps = (printer or {}).get("temperature") or {}
    tool = temps.get("tool0") or {}
    bed = temps.get("bed") or {}
    return PrinterState(
        status=status,
        progress=round(completion, 1) if completion is not None else None,
        remaining_s=prog.get("printTimeLeft") if status in (Status.PRINTING, Status.PAUSED) else None,
        job_name=Path(name).stem if name else None,
        nozzle_temp=tool.get("actual"),
        nozzle_target=tool.get("target"),
        bed_temp=bed.get("actual"),
        bed_target=bed.get("target"),
        error=job.get("error") or (job.get("state") if status == Status.ERROR else None),
    )


class OctoPrintAdapter(PollingAdapter):
    kind = "octoprint"
    accepts = (".gcode",)
    secret_keys = ("api_key",)

    def headers(self):
        return {"X-Api-Key": self.config.get("api_key", "")}

    async def poll(self):
        job = (await self.request("GET", "/api/job")).json()
        printer = None
        if self._client:
            r = await self._client.get("/api/printer")  # 409 when the printer is not connected
            if r.status_code == 200:
                printer = r.json()
        st = parse(job, printer)
        if st.status == Status.OFFLINE:
            st.error = "OctoPrint kører, men printeren er ikke forbundet"
        return st

    async def pause(self):
        await self.request("POST", "/api/job", json={"command": "pause", "action": "pause"})

    async def resume(self):
        await self.request("POST", "/api/job", json={"command": "pause", "action": "resume"})

    async def cancel(self):
        await self.request("POST", "/api/job", json={"command": "cancel"})

    async def start_print(self, path, filename, options):
        with open(path, "rb") as fh:
            await self.request("POST", "/api/files/local", files={"file": (filename, fh)},
                               data={"select": "true", "print": "true"}, timeout=300)
