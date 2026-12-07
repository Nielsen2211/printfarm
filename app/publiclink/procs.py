"""Child processes for the tunnel programs: output capture, restarts, and cleanup after a restart of Spoolmill."""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
import signal
import time
from pathlib import Path

log = logging.getLogger(__name__)


class Proc:
    """One run of a program. stdout and stderr are read line by line into `lines` and passed to `on_line`."""

    def __init__(self, name: str, on_line=None, pids: "PidFile | None" = None):
        self.name, self.on_line, self.pids = name, on_line, pids
        self.proc: asyncio.subprocess.Process | None = None
        self.lines: collections.deque[str] = collections.deque(maxlen=60)
        self._reader: asyncio.Task | None = None
        self.started = 0.0

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def output(self, n: int = 12) -> str:
        return "\n".join(list(self.lines)[-n:])

    async def start(self, args: list[str], env: dict | None = None):
        self.lines.clear()
        full_env = {**os.environ, **(env or {})}
        self.proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL, env=full_env, start_new_session=True)
        self.started = time.monotonic()
        if self.pids:
            self.pids.add(self.name, self.proc.pid)
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        assert self.proc and self.proc.stdout
        while True:
            raw = await self.proc.stdout.readline()
            if not raw:
                break
            line = raw.decode(errors="replace").rstrip()
            if not line:
                continue
            self.lines.append(line)
            if self.on_line:
                try:
                    r = self.on_line(line)
                    if asyncio.iscoroutine(r):
                        await r
                except Exception:  # noqa: BLE001 - a bad handler must not stop the reader
                    log.exception("output handler for %s failed", self.name)

    async def wait(self, timeout: float | None = None) -> int | None:
        """Exit code, or None when it is still running after `timeout` seconds."""
        if not self.proc:
            return None
        try:
            code = await asyncio.wait_for(self.proc.wait(), timeout)
        except asyncio.TimeoutError:
            return None
        if self._reader:
            try:
                await asyncio.wait_for(self._reader, 2)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        if self.pids:
            self.pids.remove(self.name)
        return code

    async def stop(self):
        if self.running:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass
            if await self.wait(8) is None and self.running:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
                await self.wait(3)
        if self.pids:
            self.pids.remove(self.name)


class Daemon:
    """Keeps a program running: starts it again after it stops, waiting longer each time it fails quickly."""

    def __init__(self, name: str, args, env=None, on_line=None, on_exit=None, pids: "PidFile | None" = None):
        self.proc = Proc(name, on_line, pids)
        self.args, self.env, self.on_exit = args, env, on_exit
        self.task: asyncio.Task | None = None
        self.restarts = 0

    @property
    def running(self) -> bool:
        return self.proc.running

    def start(self):
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._loop())

    async def _loop(self):
        backoff = 2.0
        while True:
            try:
                await self.proc.start(self.args() if callable(self.args) else self.args,
                                      self.env() if callable(self.env) else self.env)
            except OSError as e:
                self.proc.lines.append(str(e))
                code = -1
            else:
                code = await self.proc.wait()
            if self.on_exit:
                r = self.on_exit(code)
                if asyncio.iscoroutine(r):
                    await r
            if time.monotonic() - self.proc.started > 120:
                backoff = 2.0
            self.restarts += 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60.0)

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self.task = None
        await self.proc.stop()


class PidFile:
    """Remembers our child processes, so a restarted Spoolmill (same PID after exec) can stop the old ones."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}

    def _write(self, d: dict):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(d))
        except OSError:
            pass

    def add(self, name: str, pid: int):
        d = self._read()
        d[name] = pid
        self._write(d)

    def remove(self, name: str):
        d = self._read()
        if d.pop(name, None) is not None:
            self._write(d)

    def kill_leftovers(self, words=("tailscale", "cloudflared")):
        for name, pid in self._read().items():
            try:
                cmd = Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace")
            except (OSError, ValueError):
                continue
            if any(w in cmd for w in words):
                log.info("stopping old %s (pid %s)", name, pid)
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except OSError:
                    pass
                for _ in range(30):
                    try:
                        if os.waitpid(int(pid), os.WNOHANG) != (0, 0):
                            break
                    except ChildProcessError:
                        if not Path(f"/proc/{int(pid)}").exists():
                            break
                    time.sleep(0.1)
        self._write({})
