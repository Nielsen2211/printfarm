"""A pretend printer for trying the software and for tests, no hardware needed."""
from __future__ import annotations

import asyncio
import random
from pathlib import Path

from ..models import AdapterError, PrinterState, Status
from .base import PrinterAdapter
from ..i18n import tr
from .bambu_errors import explain as explain_bambu

TICK_S = 1.0


class SimulatorAdapter(PrinterAdapter):
    kind = "simulator"
    accepts = (".3mf", ".gcode")
    capabilities = PrinterAdapter.capabilities | {"gcode"}

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        # speed: how many simulated seconds pass per real second
        self.speed = float(config.get("speed", 60))
        self.fail_rate = float(config.get("fail_rate", 0))
        self._task: asyncio.Task | None = None
        self.gcode_sent: list[str] = []
        self._job: dict | None = None
        initial = config.get("initial")
        self.state = PrinterState(status=Status.IDLE, nozzle_temp=24, bed_temp=24, nozzle_target=0, bed_target=0)
        if initial == "printing":
            self._begin(config.get("job_name", "Demo-print"), int(config.get("duration_s", 3 * 3600)),
                        done=random.uniform(0.05, 0.9))
        elif initial in ("finished", "failed", "error", "paused"):
            self.state.status = Status(initial)
            self.state.job_name = config.get("job_name", "Demo-print")
            if initial == "error":
                self.state.error = tr("Filament missing")
            if initial == "paused" and config.get("model_codes", True):
                # Like a real Bambu with an AMS: paused because a slot ran out (shows the explained code in the UI).
                self.state.alerts = [explain_bambu("0700_2100_0002_0001", "P1S")]
                self.state.error = tr("Filament ran out")

    def _begin(self, name: str, duration_s: int, done: float = 0.0):
        self._job = {"name": name, "duration": duration_s, "elapsed": duration_s * done, "total_layers": 200}
        self.state = PrinterState(status=Status.PRINTING, job_name=name, nozzle_target=220, bed_target=60,
                                  nozzle_temp=220, bed_temp=60)
        self._refresh()

    def _refresh(self):
        j = self._job
        if not j:
            return
        frac = min(1.0, j["elapsed"] / j["duration"])
        self.state.progress = round(frac * 100, 1)
        self.state.remaining_s = int(j["duration"] - j["elapsed"])
        self.state.elapsed_s = int(j["elapsed"])
        self.state.layer = int(frac * j["total_layers"])
        self.state.total_layers = j["total_layers"]

    async def _start(self):
        self.emit(self.state)
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task:
            self._task.cancel()

    async def _run(self):
        while True:
            await asyncio.sleep(TICK_S)
            s = self.state
            if s.status == Status.PRINTING and self._job:
                self._job["elapsed"] += TICK_S * self.speed
                self._refresh()
                s.nozzle_temp = round(220 + random.uniform(-0.8, 0.8), 1)
                s.bed_temp = round(60 + random.uniform(-0.3, 0.3), 1)
                if self.fail_rate and random.random() < self.fail_rate * TICK_S * self.speed / 3600:
                    s.status, s.error, s.remaining_s = Status.FAILED, tr("Simulated failure: print came loose from the plate"), None
                    self._cool()
                elif self._job["elapsed"] >= self._job["duration"]:
                    s.status, s.remaining_s, s.progress = Status.FINISHED, None, 100.0
                    self._job = None
                    self._cool()
                self.emit(PrinterState(**{**s.__dict__}))
            elif s.status not in (Status.PRINTING, Status.PAUSED) and (s.nozzle_temp or 0) > 30:
                s.nozzle_temp = round(max(24, s.nozzle_temp - 6), 1)
                s.bed_temp = round(max(24, (s.bed_temp or 24) - 2), 1)
                self.emit(PrinterState(**{**s.__dict__}))

    def _cool(self):
        self.state.nozzle_target = 0
        self.state.bed_target = 0

    async def pause(self):
        if self.state.status != Status.PRINTING:
            raise AdapterError(tr("The printer isn't printing"))
        self.state.status = Status.PAUSED
        self.emit(PrinterState(**{**self.state.__dict__}))

    async def resume(self):
        if self.state.status != Status.PAUSED:
            raise AdapterError(tr("The printer isn't paused"))
        self.state.status = Status.PRINTING
        self.state.alerts, self.state.error = [], None
        self.emit(PrinterState(**{**self.state.__dict__}))

    async def cancel(self):
        if self.state.status not in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("There's no print to stop"))
        self._job = None
        self.state.status, self.state.remaining_s = Status.FAILED, None
        self.state.error = tr("Stopped by user")
        self._cool()
        self.emit(PrinterState(**{**self.state.__dict__}))

    async def send_gcode(self, script: str):
        if self.state.status in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("The printer is busy"))
        self.gcode_sent.append(script)

    # ---- firmware: a pretend printer Spoolmill can update (config firmware_version / firmware_latest)
    firmware_method = "printfarm"
    firmware_checks_online = True

    def _fw(self) -> dict:
        if not hasattr(self, "_fw_state"):
            cur = str(self.config.get("firmware_version") or "2.1.0")
            self._fw_state = {"version": cur, "latest": str(self.config.get("firmware_latest") or cur), "busy": False}
        return self._fw_state

    async def firmware(self):
        fw = self._fw()
        update = fw["latest"] != fw["version"]
        return {"components": [{"id": "firmware", "name": "Printer", "version": fw["version"], "latest": fw["latest"],
                                "update": update, "can_install": update, "note": ""}], "busy": fw["busy"]}

    async def update_firmware(self, ids):
        if self.state.status in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("The printer is busy"))
        fw = self._fw()
        fw["busy"] = True

        async def finish():
            await asyncio.sleep(float(self.config.get("firmware_seconds", 2)))
            fw.update(version=fw["latest"], busy=False)
        asyncio.get_running_loop().create_task(finish())

    async def put_firmware_file(self, path, filename):
        self.files_received = getattr(self, "files_received", []) + [filename]
        return "sd"

    async def start_print(self, path: Path, filename: str, options: dict):
        if self.state.status in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("The printer is busy"))
        duration = int(options.get("duration_s") or random.randint(45, 300) * 60)
        self._begin(Path(filename).stem, duration)
        self.emit(PrinterState(**{**self.state.__dict__}))
