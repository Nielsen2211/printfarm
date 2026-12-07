"""Talks to the root helper (packaging/printernet/printfarm-printernet) through sudo.

PrintFarm never runs as root. install.sh copies the helper to /usr/local/sbin (owned by root, so PrintFarm cannot
change it) and allows exactly that program in /etc/sudoers.d/printfarm-printernet. Tests point
PRINTFARM_PRINTERNET_HELPER at a fake program.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

INSTALLED = Path("/usr/local/sbin/printfarm-printernet")       # install.sh (git installs, Raspberry Pi image)
PACKAGED = Path("/usr/lib/printfarm/printfarm-printernet")      # .deb / .rpm
VERSION = 2          # the helper version this PrintFarm expects (the helper's own VERSION)


class HelperError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


def command() -> list[str] | None:
    """How to run the helper here, or None when it is not installed."""
    fake = os.environ.get("PRINTFARM_PRINTERNET_HELPER")
    if fake:
        return [sys.executable, fake] if fake.endswith(".py") else [fake]
    path = next((p for p in (INSTALLED, PACKAGED) if p.exists()), None)
    if path is None:
        return None
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return [str(path)]
    if not shutil.which("sudo"):
        return None
    return ["sudo", "-n", str(path)]


async def _talk(proc, payload: dict | None) -> tuple[bytes, bytes]:
    if payload is None:
        return await proc.communicate()
    try:
        return await proc.communicate(json.dumps(payload).encode())
    except (BrokenPipeError, ConnectionResetError, RuntimeError):
        # the helper stopped before reading what we sent: keep what it said
        out, err = await asyncio.gather(proc.stdout.read(), proc.stderr.read())
        await proc.wait()
        return out, err


async def call(cmd: str, payload: dict | None = None, timeout: float = 90, base: list[str] | None = None) -> dict:
    """Run one helper command. ``base``: another root helper (app/wifi uses printfarm-wifi the same way)."""
    base = base if base is not None else command()
    if not base:
        raise HelperError("no_helper")
    try:
        # no stdin unless there is something to send: a helper that exits at once (e.g. sudo refused it) must
        # not make the write fail, which with uvloop is a RuntimeError that would stop PrintFarm from starting
        proc = await asyncio.create_subprocess_exec(
            *base, cmd, stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(_talk(proc, payload), timeout)
    except asyncio.TimeoutError:
        raise HelperError("timeout")
    except OSError as e:
        raise HelperError("no_helper", str(e))
    text = out.decode(errors="replace").strip()
    try:
        data = json.loads(text.splitlines()[-1]) if text else {}
    except ValueError:
        data = {}
    if proc.returncode != 0 or "error" in data:
        e = err.decode(errors="replace").strip()
        if "password is required" in e or "not allowed" in e or "sudoers" in e:
            raise HelperError("no_sudo", e[:300])
        raise HelperError(data.get("error") or "failed", data.get("detail") or e[:300] or text[:300])
    return data
