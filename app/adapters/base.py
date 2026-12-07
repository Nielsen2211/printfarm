"""Base class every printer connection implements."""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable

from ..models import AdapterError, PrinterState

UpdateCallback = Callable[[PrinterState], None]


class PrinterAdapter(ABC):
    kind: str = "base"
    #: Which actions the adapter supports; the UI hides the others.
    capabilities: frozenset[str] = frozenset({"pause", "resume", "cancel", "print"})
    #: Which upload file types the printer accepts.
    accepts: tuple[str, ...] = (".gcode",)
    #: Config keys holding secrets; masked when sent to the browser.
    secret_keys: tuple[str, ...] = ()

    def __init__(self, config: dict, on_update: UpdateCallback):
        self.config = config
        self._on_update = on_update
        self.state = PrinterState()
        self.loop: asyncio.AbstractEventLoop | None = None

    def emit(self, state: PrinterState) -> None:
        """Report a new state. Must be called on the event loop thread."""
        self.state = state
        self._on_update(state)

    def emit_threadsafe(self, state: PrinterState) -> None:
        if self.loop is None:
            return
        self.loop.call_soon_threadsafe(self.emit, state)

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        await self._start()

    @abstractmethod
    async def _start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def pause(self) -> None: ...

    @abstractmethod
    async def resume(self) -> None: ...

    @abstractmethod
    async def cancel(self) -> None: ...

    @abstractmethod
    async def start_print(self, path: Path, filename: str, options: dict) -> None: ...

    async def send_gcode(self, script: str) -> None:
        """Optional: run G-code or a printer macro (adapters that can add "gcode" to ``capabilities``).
        Used by e.g. automatic plate changers that are driven by a macro after a print."""
        raise AdapterError("This printer can not receive G-code from Spoolmill")

    async def describe(self) -> dict:
        """Optional: name/model the printer reports about itself, used to pre-fill the add-printer form."""
        return {}

    # ---- firmware (see app/firmware/) ----------------------------------
    #: How a firmware update reaches this printer:
    #:   "printfarm" Spoolmill installs it through the printer's own API (``update_firmware``),
    #:   "storage"   Spoolmill copies an update file onto the printer's SD card / USB stick
    #:               (``put_firmware_file``) and the owner starts it on the printer's screen,
    #:   "screen"    only on the printer's screen (it downloads the update itself and needs internet),
    #:   "manual"    Spoolmill can only tell; the owner follows the maker's guide.
    firmware_method: str = "manual"
    #: True when the printer looks for updates on the internet by itself (Klipper, OctoPrint, most screens).
    firmware_checks_online: bool = False

    async def firmware(self) -> dict | None:
        """Optional: what the printer runs, as {"components": [...], "busy": bool}.

        A component is {"id", "name", "version", "latest": str | None, "update": bool | None,
        "can_install": bool, "note": str}. ``latest``/``update`` are None when only the printer knows.
        """
        return None

    async def refresh_firmware(self) -> None:
        """Optional: ask the printer to look for new versions now (it may need internet)."""

    async def update_firmware(self, ids: list[str]) -> None:
        """Optional (firmware_method "printfarm"): install the newer version of the given components.
        Only called while the printer is not printing. May return before the update is finished; then
        ``firmware()["busy"]`` is True until it is."""
        raise AdapterError("This printer can't be updated from Spoolmill")

    async def put_firmware_file(self, path: Path, filename: str) -> str:
        """Optional (firmware_method "storage"): copy an update file onto the printer's storage.
        Returns where it went (shown to the owner)."""
        raise AdapterError("This printer can't receive update files from Spoolmill")

    async def camera(self) -> dict | None:
        """Optional: the printer's own camera as {"url", "format": "mjpeg" | "ffmpeg" | "webpage", "label"}.

        "ffmpeg" means a video stream (RTSP, FLV, ...) that must be turned into pictures with ffmpeg;
        "webpage" is a page on the printer that shows the camera, which we can only link to.
        """
        return None
