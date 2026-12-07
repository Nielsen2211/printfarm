"""/api/wifi: which Wi-Fi this computer is on, networks nearby, join or forget one, and the setup Wi-Fi.

Everything that changes the machine runs in the root helper packaging/setup/printfarm-wifi (installed by install.sh
as /usr/local/sbin/printfarm-wifi with a sudoers rule, like the printer network helper). Joining a network runs in
the background: the browser often reaches Spoolmill over the very Wi-Fi that changes, so it asks again afterwards.
Tests point SPOOLMILL_WIFI_HELPER at a fake program.
"""
from __future__ import annotations

import asyncio
import os
import platform
import shutil
import sys
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..i18n import tr
from ..printernet import helper as runner
from ..printernet.helper import HelperError
from ..printernet.service import INSTALL_CMD
from . import da  # noqa: F401 - registers the Danish texts

INSTALLED = Path("/usr/local/sbin/printfarm-wifi")
PACKAGED = Path("/usr/lib/printfarm/printfarm-wifi")

TEXTS = {
    "no_helper": "Wi-Fi settings need a small helper that is installed with Spoolmill on Linux. Run this once on the computer: {cmd}",
    "no_sudo": "The Wi-Fi helper is not allowed to run. Run this once on the computer: {cmd}",
    "no_networkmanager": "This computer does not use NetworkManager, which the Wi-Fi settings need (Raspberry Pi OS Bookworm or newer has it).",
    "no_wifi": "This computer has no Wi-Fi.",
    "unsupported_os": "Wi-Fi settings work on a Raspberry Pi or a Linux computer with Wi-Fi.",
    "docker": "Wi-Fi settings are not available when Spoolmill runs in Docker.",
    "bad_ssid": "Type the network name (up to 32 characters).",
    "bad_password": "The Wi-Fi password has 8 to 63 characters.",
    "bad_country": "Pick the country you are in.",
    "wrong_password": "Could not join {ssid}: the password looks wrong.",
    "not_found": "Could not find {ssid}. Is it nearby and switched on?",
    "timeout": "{ssid} did not answer in time. Try again closer to the router.",
    "connect_failed": "Could not join {ssid}.",
    "unsupported_security": "{ssid} uses a company login (802.1X) or old WEP security, which this page can't set up. Use a normal home or guest Wi-Fi with a password.",
    "printer_network_on": "The Wi-Fi is the printers' own network right now. Turn the printer network off first.",
    "failed": "Something went wrong: {detail}",
    "command_failed": "Something went wrong: {detail}",
}


class ConnectIn(BaseModel):
    ssid: str = Field(max_length=64)
    password: str = Field("", max_length=64)
    hidden: bool = False
    security: str = Field("", max_length=12)


class ForgetIn(BaseModel):
    uuid: str = Field(max_length=40)


class CountryIn(BaseModel):
    country: str = Field(max_length=2)


class HotspotIn(BaseModel):
    on: bool


class AutoIn(BaseModel):
    hotspot: bool


def command() -> list[str] | None:
    fake = os.environ.get("SPOOLMILL_WIFI_HELPER")
    if fake:
        return [sys.executable, fake] if fake.endswith(".py") else [fake]
    path = next((p for p in (INSTALLED, PACKAGED) if p.exists()), None)
    if path is None:
        return None
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return [str(path)]
    return ["sudo", "-n", str(path)] if shutil.which("sudo") else None


def create_router(app) -> APIRouter:
    r = APIRouter(prefix="/api/wifi")
    install_kind = os.environ.get("SPOOLMILL_INSTALL", "")
    job: dict = {}          # the network being joined right now: {"ssid", "started"}
    tasks: set = set()

    def reason() -> str:
        if install_kind == "docker":
            return "docker"
        if platform.system() != "Linux" and not os.environ.get("SPOOLMILL_WIFI_HELPER"):
            return "unsupported_os"
        return "" if command() else "no_helper"

    def fail(code: str, detail: str = "", ssid: str = "", status: int = 409):
        raise HTTPException(status, tr(TEXTS.get(code, TEXTS["failed"]), cmd=INSTALL_CMD, detail=detail, ssid=ssid))

    async def call(cmd: str, payload: dict | None = None, timeout: float = 90) -> dict:
        try:
            return await runner.call(cmd, payload, timeout, base=command() or [])
        except HelperError as e:
            fail(e.code, e.detail, (payload or {}).get("ssid", ""))

    def via_wifi(request: Request, st: dict) -> bool:
        server = (request.scope.get("server") or ("", 0))[0] or ""
        wifi = st.get("wifi") or {}
        return any(a.split("/")[0] == server for a in wifi.get("addresses") or [])

    def explain(last: dict) -> str:
        if not last or last.get("ok"):
            return ""
        return tr(TEXTS.get(last.get("error", ""), TEXTS["connect_failed"]), ssid=last.get("ssid", ""), detail="", cmd="")

    @r.get("")
    async def status(request: Request):
        why = reason()
        if why:
            return {"supported": False, "reason": why, "reason_text": tr(TEXTS[why], cmd=INSTALL_CMD), "install_cmd": INSTALL_CMD}
        try:
            st = await runner.call("status", None, 30, base=command())
        except HelperError as e:
            code = e.code if e.code in TEXTS else "failed"
            return {"supported": False, "reason": code, "reason_text": tr(TEXTS[code], cmd=INSTALL_CMD, detail=e.detail, ssid=""),
                    "install_cmd": INSTALL_CMD}
        if not st.get("tools", {}).get("nmcli"):
            return {"supported": False, "reason": "no_networkmanager", "reason_text": tr(TEXTS["no_networkmanager"])}
        if not st.get("wifi"):
            return {"supported": False, "reason": "no_wifi", "reason_text": tr(TEXTS["no_wifi"]), "status": st}
        last = st.get("last") or {}
        return {"supported": True, "status": st, "via_wifi": via_wifi(request, st), "joining": job.get("ssid") or "",
                "last": last, "last_text": explain(last) if last.get("at", 0) > time.time() - 900 else ""}

    @r.post("/scan")
    async def scan():
        return await call("scan", None, 40)

    @r.post("/connect", status_code=202)
    async def connect(body: ConnectIn):
        if job:
            raise HTTPException(409, tr("Already joining {ssid}. Wait a moment.", ssid=job["ssid"]))
        payload = {"ssid": body.ssid, "password": body.password, "hidden": body.hidden, "security": body.security}
        if reason():
            fail(reason())
        job.update(ssid=body.ssid, started=time.time())

        async def run():
            try:
                await runner.call("connect", payload, 120, base=command())
            except HelperError:
                pass        # the helper remembers the outcome; GET /api/wifi explains it
            finally:
                job.clear()
        t = asyncio.create_task(run())
        tasks.add(t)
        t.add_done_callback(tasks.discard)
        return {"joining": body.ssid}

    @r.post("/forget")
    async def forget(body: ForgetIn):
        return await call("forget", {"uuid": body.uuid})

    @r.post("/country")
    async def country(body: CountryIn):
        return await call("country", {"country": body.country.upper()}, 60)

    @r.post("/hotspot")
    async def hotspot(body: HotspotIn):
        return await call("hotspot-on" if body.on else "hotspot-off", None, 90)

    @r.put("/auto")
    async def auto(body: AutoIn):
        return await call("set-auto", {"hotspot": body.hotspot})

    return r
