"""One shared upstream connection per camera, fanned out to every viewer."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass
from typing import AsyncIterator, Callable

from .sources import CameraError, Msg

log = logging.getLogger(__name__)

IDLE_GRACE_S = 20.0      # keep the camera open this long after the last viewer left
RETRY_S = (2, 5, 10, 30)  # wait between reconnects while somebody is watching


@dataclass
class Frame:
    data: bytes
    mime: str
    at: float  # time.time()


class CameraHub:
    """Opens the source while somebody watches (a stream or a recent snapshot request)."""

    def __init__(self, make_source: Callable[[], object], idle_grace: float = IDLE_GRACE_S):
        self.make_source = make_source
        self.idle_grace = idle_grace
        self.latest: Frame | None = None
        self.error: Msg | str | None = None  # English; translate with sources.local()
        self.viewers: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self._last_wanted = time.monotonic()
        self._new_frame = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _ensure(self):
        self._last_wanted = time.monotonic()
        if not self.running:
            self._task = asyncio.create_task(self._run())

    def _wanted(self) -> bool:
        return bool(self.viewers) or time.monotonic() - self._last_wanted < self.idle_grace

    async def _run(self):
        failures = 0
        while self._wanted():
            source = self.make_source()
            gen = source.frames()
            try:
                async for data in gen:
                    failures = 0
                    self.error = None
                    self.latest = Frame(data, source.mime, time.time())
                    self._new_frame.set()
                    self._new_frame = asyncio.Event()
                    for q in list(self.viewers):
                        if q.full():
                            with contextlib.suppress(asyncio.QueueEmpty):
                                q.get_nowait()
                        q.put_nowait(self.latest)
                    if not self._wanted():
                        break
            except asyncio.CancelledError:
                raise
            except CameraError as e:
                self.error = e.args[0] if e.args else Msg("The camera does not answer.")
            except Exception as e:  # noqa: BLE001
                log.exception("camera failed")
                self.error = Msg("Camera error: {e}", e=e)
            finally:
                with contextlib.suppress(Exception):
                    await gen.aclose()
            if self.error:
                self._new_frame.set()  # wake snapshot waiters so they can report the error
                self._new_frame = asyncio.Event()
                for q in list(self.viewers):
                    if q.empty():
                        q.put_nowait(None)
                failures += 1
            if not self._wanted():
                break
            await asyncio.sleep(RETRY_S[min(failures, len(RETRY_S)) - 1] if failures else 0.5)

    async def stream(self) -> AsyncIterator[Frame]:
        """Frames as they arrive, starting with the latest one. Ends when the camera fails."""
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self.viewers.add(q)
        self._ensure()
        try:
            if self.latest and time.time() - self.latest.at < 3:
                yield self.latest
            while True:
                frame = await q.get()
                if frame is None:
                    raise CameraError(self.error or Msg("The camera does not answer."))
                yield frame
        finally:
            self.viewers.discard(q)
            self._last_wanted = time.monotonic()

    async def snapshot(self, max_age: float = 5.0, timeout: float = 10.0) -> Frame:
        """A recent frame; opens the camera if needed (it stays open for a short while)."""
        self._ensure()
        if self.latest and time.time() - self.latest.at <= max_age:
            return self.latest
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            ev = self._new_frame
            try:
                await asyncio.wait_for(ev.wait(), end - time.monotonic())
            except asyncio.TimeoutError:
                break
            if self.latest and time.time() - self.latest.at <= max_age:
                return self.latest
            if self.error:
                raise CameraError(self.error)
        raise CameraError(self.error or Msg("The camera did not send a picture in time."))

    async def close(self):
        self.error = self.error or Msg("The camera was restarted.")
        for q in list(self.viewers):  # wake viewers so their streams end
            with contextlib.suppress(asyncio.QueueEmpty):
                q.get_nowait()
            q.put_nowait(None)
        self.viewers.clear()
        self._last_wanted = 0
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        self._task = None
