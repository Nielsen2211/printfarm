"""Shared logic for printers that push their status over a WebSocket (Elegoo SDCP, stock Creality).

The adapter keeps one connection open, reconnects with a growing pause when it
drops, and reports the printer offline after a few failed attempts in a row.
Subclasses implement ``ws_url()``, ``on_open()`` and ``on_message()``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from ..i18n import add_translations, tr
from ..models import AdapterError, PrinterState, Status
from .base import PrinterAdapter

log = logging.getLogger(__name__)

add_translations("da", {
    "The printer is not connected": "Printeren er ikke forbundet",
    "No connection to the printer": "Ingen forbindelse til printeren",
    "Missing address": "Mangler adresse",
    "No connection ({reason})": "Ingen forbindelse ({reason})",
})

RETRY_MIN_S = 2.0
RETRY_MAX_S = 30.0
FAILS_BEFORE_OFFLINE = 2
MAX_MESSAGE = 8 * 1024 * 1024  # a Creality file list can be large


def clean_host(host: str) -> str:
    """192.168.1.50 from "http://192.168.1.50:80/" or "192.168.1.50:3030"."""
    host = (host or "").strip()
    for prefix in ("http://", "https://", "ws://", "wss://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix):]
    host = host.split("/")[0]
    if host.count(":") == 1:  # host:port, not IPv6
        host = host.split(":")[0]
    return host


class WebSocketAdapter(PrinterAdapter):
    #: seconds without any message before the connection is considered dead (None = never)
    stale_after_s: float | None = None
    #: send WebSocket pings (some printers do not answer them)
    ping_interval: float | None = 20.0

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.host = clean_host(config.get("host", ""))
        self._ws: ClientConnection | None = None
        self._task: asyncio.Task | None = None
        self._fails = 0
        self._last_msg = 0.0
        self.connected = asyncio.Event()

    # ---- to implement -----------------------------------------------------
    def ws_url(self) -> str:
        raise NotImplementedError

    async def on_open(self) -> None:
        """Called after each (re)connect, e.g. to ask for the full status."""

    def on_message(self, text: str) -> None:
        """Called for every text frame."""

    async def on_tick(self) -> None:
        """Called every few seconds while connected (polling, heartbeats)."""

    tick_s: float = 5.0

    # ---- connection ---------------------------------------------------------
    async def _start(self):
        if not self.host:
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("Missing address")))
            return
        await self.prepare()
        self._task = asyncio.create_task(self._run())

    async def prepare(self) -> None:
        """Optional set-up before the first connection (e.g. learn an id from the printer)."""

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._ws:
            await self._ws.close()

    async def _run(self):
        delay = RETRY_MIN_S
        while True:
            reason = ""
            try:
                async with connect(self.ws_url(), open_timeout=6, ping_interval=self.ping_interval,
                                   max_size=MAX_MESSAGE, proxy=None) as ws:
                    self._ws = ws
                    self._fails = 0
                    delay = RETRY_MIN_S
                    self._last_msg = time.monotonic()
                    self.connected.set()
                    await self.on_open()
                    ticker = asyncio.create_task(self._ticker())
                    try:
                        async for msg in ws:
                            self._last_msg = time.monotonic()
                            if isinstance(msg, bytes):
                                msg = msg.decode("utf-8", "replace")
                            try:
                                self.on_message(msg)
                            except Exception:  # noqa: BLE001 - one odd message must not drop the connection
                                log.exception("%s: could not read message", self.kind)
                    finally:
                        ticker.cancel()
            except asyncio.CancelledError:
                raise
            except (OSError, WebSocketException, asyncio.TimeoutError) as e:
                reason = type(e).__name__
            except Exception as e:  # noqa: BLE001
                log.exception("%s: connection error", self.kind)
                reason = type(e).__name__
            finally:
                self._ws = None
                self.connected.clear()
            self._fails += 1
            if self._fails >= FAILS_BEFORE_OFFLINE and (self.state.status != Status.OFFLINE or not self.state.error):
                self.emit(PrinterState(status=Status.OFFLINE,
                                       error=tr("No connection ({reason})", reason=reason) if reason
                                       else tr("No connection to the printer")))
            await asyncio.sleep(delay)
            delay = min(delay * 2, RETRY_MAX_S)

    async def _ticker(self):
        while True:
            await asyncio.sleep(self.tick_s)
            if self.stale_after_s and time.monotonic() - self._last_msg > self.stale_after_s and self._ws:
                log.info("%s: no messages for %ss, reconnecting", self.kind, self.stale_after_s)
                await self._ws.close()
                return
            try:
                await self.on_tick()
            except AdapterError:
                pass

    async def send_text(self, text: str) -> None:
        if not self._ws:
            raise AdapterError(tr("The printer is not connected"))
        try:
            await self._ws.send(text)
        except WebSocketException as e:
            raise AdapterError(tr("No connection to the printer")) from e

    async def send_json(self, payload: dict) -> None:
        await self.send_text(json.dumps(payload))

    async def wait_connected(self, timeout: float) -> bool:
        try:
            await asyncio.wait_for(self.connected.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False
