"""Shared logic for printers we poll over HTTP (Klipper/Moonraker, OctoPrint)."""
from __future__ import annotations

import asyncio
import logging

import httpx

from ..models import AdapterError, PrinterState, Status
from .base import PrinterAdapter
from ..i18n import tr

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 2.0
MISSES_BEFORE_OFFLINE = 3


def base_url(host: str, default_port: int | None = None) -> str:
    host = (host or "").strip().rstrip("/")
    if not host:
        return ""
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
        if default_port and ":" not in host.split("//", 1)[1]:
            host += f":{default_port}"
    return host


class PollingAdapter(PrinterAdapter):
    default_port: int | None = None

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.url = base_url(config.get("host", ""), self.default_port)
        self._client: httpx.AsyncClient | None = None
        self._task: asyncio.Task | None = None
        self._misses = 0

    def headers(self) -> dict:
        return {}

    def auth(self):
        """Optional httpx auth (e.g. httpx.DigestAuth) for printers that need it."""
        return None

    async def _start(self):
        if not self.url:
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("Missing address")))
            return
        self._client = httpx.AsyncClient(base_url=self.url, headers=self.headers(), auth=self.auth(), timeout=5.0, trust_env=False)
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task:
            self._task.cancel()
        if self._client:
            await self._client.aclose()

    async def _run(self):
        while True:
            try:
                state = await self.poll()
                self._misses = 0
                self.emit(state)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - network errors of all kinds
                self._misses += 1
                if self._misses >= MISSES_BEFORE_OFFLINE and self.state.status != Status.OFFLINE:
                    self.emit(PrinterState(status=Status.OFFLINE, error=tr("No connection ({error})", error=type(e).__name__)))
            await asyncio.sleep(POLL_INTERVAL_S)

    async def poll(self) -> PrinterState:
        raise NotImplementedError

    async def request(self, method: str, path: str, **kw) -> httpx.Response:
        if not self._client:
            raise AdapterError(tr("The printer isn't connected"))
        try:
            r = await self._client.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise AdapterError(tr("No connection to the printer: {e}", e=e)) from e
        if r.status_code >= 400:
            raise AdapterError(tr("The printer answered {code}: {text}", code=r.status_code, text=r.text[:200]))
        return r
