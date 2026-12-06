"""Creality printers with stock Creality OS: K1, K1C, K1 Max, K1 SE, K2 (Pro/Plus), Creality Hi,
Ender-3 V3 / V3 KE / V3 Plus, Ender-5 Max, CR-10 SE (and printers with a Nebula Pad).

No root needed. The printer pushes its status as JSON over a WebSocket on port 9999
(the same one Creality Print uses) and sends ``{"ModeCode":"heart_beat"}`` which must be
answered with ``ok``. Commands are ``{"method":"set","params":{...}}``. Files are
uploaded with ``POST /upload/<name>`` on port 80 and started with
``opGcodeFile: "printprt:<full path>"``. Camera: MJPEG on port 8080 (K1 family on older
firmware, Hi, Ender-3 V3 with the camera accessory); the K2 family and newer K1 firmware
use WebRTC on port 8000 instead.

Rooted printers with Moonraker can also use the Klipper adapter.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from urllib.parse import quote

import httpx

from ..i18n import add_translations, tr
from ..models import AdapterError, PrinterState, Status
from .fwutil import find_version, screen_firmware
from .wsbase import WebSocketAdapter

log = logging.getLogger(__name__)

add_translations("da", {
    "Creality error {code}": "Creality-fejl {code}",
    "The printer is running a self-test": "Printeren kører en selvtest",
    "Upload to the printer failed: {reason}": "Upload til printeren fejlede: {reason}",
})

WS_PORT = 9999
HTTP_PORT = 80
MJPEG_PORT = 8080
WEBRTC_PORT = 8000

# Board codes some models report instead of a name.
BOARD_MODELS = {
    "F001": "Ender-3 V3", "F002": "Ender-3 V3 Plus", "F003": "CR-10 SE", "F004": "Ender-5 Max",
    "F005": "Ender-3 V3 KE", "F008": "K2 Plus", "F012": "K2 Pro", "F016": "K2 SE", "F018": "Hi", "F021": "K2",
}
# Models that keep G-code under /usr/data; the rest use /mnt/UDISK (used only when the printer lists no files).
USR_DATA_MODELS = {"F001", "F002", "F003", "F004", "F005", "F016", "K1", "K1 MAX", "K1 SE", "K1C"}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def model_name(d: dict) -> str:
    raw = str(d.get("model") or "").strip()
    ver = str(d.get("modelVersion") or "").upper()
    for code, name in BOARD_MODELS.items():
        if raw.upper() == code or (not raw and code in ver):
            return name
    return raw.replace("_CFS-C", "").replace("CR-K1", "K1").strip()


def is_webrtc(d: dict) -> bool:
    m = model_name(d).upper()
    return d.get("webrtcSupport") == 1 or m.startswith("K2")


def parse_status(d: dict) -> PrinterState:
    """Map the merged Creality status fields to a PrinterState.

    ``state``: 0 idle, 1 printing, 2 finished, 4 stopped, 5 paused, 7 stopping, 9 starting.
    """
    state = d.get("state")
    state = int(state) if isinstance(state, (int, float)) or str(state).isdigit() else None
    filename = str(d.get("printFileName") or "")
    progress = _num(d.get("printProgress"))
    if progress is None:
        progress = _num(d.get("dProgress"))
    left = _num(d.get("printLeftTime"))
    err = d.get("err")
    code = _num(err.get("errcode")) if isinstance(err, dict) else _num(err)
    self_test = _num(d.get("withSelfTest"))
    error = None

    if state == 5:
        status = Status.PAUSED
    elif state in (1, 7, 9):
        status = Status.PRINTING if state == 1 else Status.PREPARING if state == 9 else Status.PRINTING
        if state == 1 and progress is not None and progress >= 100 and not (left and left > 0):
            status = Status.FINISHED
    elif state == 2:
        status = Status.FINISHED
    elif state == 4:
        status = Status.FAILED
    else:
        status = Status.IDLE
    if status in (Status.PRINTING,) and (progress or 0) < 1 and self_test and 1 <= self_test <= 99:
        status = Status.PREPARING
    if code:
        error = tr("Creality error {code}", code=int(code))
        key = err.get("key") if isinstance(err, dict) else None
        if key:
            error += f" ({key})"
        if status == Status.IDLE:
            status = Status.ERROR
    has_job = status not in (Status.IDLE, Status.ERROR)
    active = status in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    if status == Status.FINISHED:
        progress = 100.0
    return PrinterState(
        status=status,
        progress=progress if has_job else None,
        remaining_s=int(left) if active and left is not None and left >= 0 else None,
        job_name=Path(filename).stem if filename and has_job else None,
        layer=int(d["layer"]) if has_job and _num(d.get("layer")) is not None else None,
        total_layers=int(d["TotalLayer"]) if has_job and _num(d.get("TotalLayer")) else None,
        nozzle_temp=_num(d.get("nozzleTemp")),
        nozzle_target=_num(d.get("targetNozzleTemp")),
        bed_temp=_num(d.get("bedTemp0")),
        bed_target=_num(d.get("targetBedTemp0")),
        chamber_temp=_num(d.get("boxTemp")) or None,
        error=error,
    )


def listed_path(reply: dict, filename: str) -> str | None:
    """Full path of filename in a reqGcodeFile reply (K2: retGcodeFileInfo2 list; K1: "folder:name:size;..." text)."""
    files = reply.get("retGcodeFileInfo2")
    if isinstance(files, list):
        for f in files:
            p = f.get("path") if isinstance(f, dict) else None
            if isinstance(p, str) and p.endswith("/" + filename):
                return p
        return None
    info = reply.get("retGcodeFileInfo")
    text = info.get("fileInfo") if isinstance(info, dict) else None
    if not isinstance(text, str):
        return None
    for entry in text.split(";"):
        folder, sep, rest = entry.partition(":")
        if sep and rest.startswith(filename + ":"):
            return f"{folder}/{filename}"
    return None


class CrealityAdapter(WebSocketAdapter):
    kind = "creality"
    accepts = (".gcode",)
    ping_interval = None   # the printer has its own heartbeat
    stale_after_s = 45.0
    tick_s = 10.0

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self._raw: dict = {}
        self._waiting: dict[str, asyncio.Future] = {}

    def ws_url(self):
        return f"ws://{self.host}:{WS_PORT}"

    async def on_open(self):
        await self.send_json({"method": "get", "params": {"ReqPrinterPara": 1}})

    async def on_tick(self):
        # the web UI asks now and then; some firmware stops pushing without it
        await self.send_json({"method": "get", "params": {"ReqPrinterPara": 1}})

    def on_message(self, text):
        if text == "ok":
            return
        msg = json.loads(text)
        if not isinstance(msg, dict):
            return
        if msg.get("ModeCode") == "heart_beat":
            asyncio.ensure_future(self._pong())
            return
        for key in list(self._waiting):
            if key in msg:
                fut = self._waiting.pop(key)
                if not fut.done():
                    fut.set_result(msg)
        msg.pop("retGcodeFileInfo", None)
        msg.pop("retGcodeFileInfo2", None)
        self._raw.update(msg)
        if any(k in msg for k in ("state", "printProgress", "nozzleTemp", "bedTemp0", "printFileName", "err")):
            self.emit(parse_status(self._raw))

    async def _pong(self):
        try:
            await self.send_text("ok")
        except AdapterError:
            pass

    async def ask(self, params: dict, reply_key: str, wait: float = 6) -> dict:
        fut = asyncio.get_running_loop().create_future()
        self._waiting[reply_key] = fut
        try:
            await self.send_json({"method": "get", "params": params})
            return await asyncio.wait_for(fut, wait)
        except asyncio.TimeoutError:
            return {}
        finally:
            self._waiting.pop(reply_key, None)

    async def _set(self, **params):
        await self.send_json({"method": "set", "params": params})

    async def pause(self):
        await self._set(pause=1)

    async def resume(self):
        await self._set(pause=0)

    async def cancel(self):
        await self._set(stop=1)

    async def start_print(self, path, filename, options):
        if not self.connected.is_set():
            raise AdapterError(tr("The printer is not connected"))
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=600.0), trust_env=False) as client:
                with open(path, "rb") as fh:
                    r = await client.post(f"http://{self.host}:{HTTP_PORT}/upload/{quote(filename)}",
                                          files={"file": (filename, fh, "application/octet-stream")})
            if r.status_code >= 400:
                raise AdapterError(tr("Upload to the printer failed: {reason}", reason=r.status_code))
        except httpx.HTTPError as e:
            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=type(e).__name__)) from e
        full = None
        for _ in range(3):  # the printer may need a moment to list a file it just got
            reply = await self.ask({"reqGcodeFile": 1}, "retGcodeFileInfo2" if is_webrtc(self._raw) else "retGcodeFileInfo")
            full = listed_path(reply, filename) if reply else None
            if full:
                break
            await asyncio.sleep(1)
        if not full:
            m = model_name(self._raw).upper()
            board = str(self._raw.get("model") or "").upper()
            root = "/usr/data" if m in USR_DATA_MODELS or board in USR_DATA_MODELS else "/mnt/UDISK"
            full = f"{root}/printer_data/gcodes/{filename}"
        await self._set(opGcodeFile=f"printprt:{full}")

    async def camera(self) -> dict | None:
        """MJPEG on port 8080, or (K2 family, newer K1 firmware) a WebRTC page on port 8000 we can only link to."""
        if is_webrtc(self._raw):
            return {"url": f"http://{self.host}:{WEBRTC_PORT}/", "format": "webpage", "label": "Creality"}
        return {"url": f"http://{self.host}:{MJPEG_PORT}/?action=stream", "format": "mjpeg", "label": "Creality"}

    # Creality OS checks for updates itself and installs them from the screen (needs internet).
    firmware_method = "screen"
    firmware_checks_online = True

    async def firmware(self):
        return screen_firmware(find_version(self._raw))

    async def describe(self):
        if not self._raw.get("hostname"):
            await asyncio.sleep(1.0)
        return {k: v for k, v in {"name": str(self._raw.get("hostname") or ""),
                                  "model": model_name(self._raw)}.items() if v}


async def identify_creality(host: str, timeout: float = 2.5) -> dict | None:
    """Ask the WebSocket on port 9999 who it is. Returns a discovery item or None."""
    from websockets.asyncio.client import connect
    merged: dict = {}
    try:
        async with asyncio.timeout(timeout):
            async with connect(f"ws://{host}:{WS_PORT}", open_timeout=timeout, ping_interval=None, proxy=None) as ws:
                await ws.send(json.dumps({"method": "get", "params": {"ReqPrinterPara": 1}}))
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        merged.update(msg)
                    if merged.get("model") or merged.get("hostname") or merged.get("modelVersion"):
                        break
    except (Exception, asyncio.TimeoutError):  # noqa: BLE001 - whatever went wrong, judge by what arrived
        pass
    if not any(k in merged for k in ("model", "hostname", "modelVersion", "nozzleTemp", "printProgress")):
        return None
    return {"kind": "creality", "host": host, "serial": "", "name": str(merged.get("hostname") or ""),
            "model": model_name(merged)}
