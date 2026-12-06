"""Anycubic printers in LAN Mode: Kobra 3 (V2, Combo, Max), Kobra S1 (Max), Kobra 4 and other models
with Anycubic's "LAN Mode" (Settings → Network → LAN Mode on the printer).

How it works (no cloud account, no root):

1. ``GET http://<ip>:18910/info`` answers with the model, serial, a token and ``ctrlInfoUrl``.
2. A signed ``POST`` to that URL (``sign = md5(md5(token[:16]) + ts + nonce)``) returns the
   MQTT login, AES-CBC encrypted with key ``token[16:32]`` and the reply's own token as IV.
3. The printer's MQTT broker (TLS, port 9883) pushes reports on
   ``anycubic/anycubicCloud/v1/printer/public/<modelId>/<deviceId>/<type>/report`` and takes
   commands on ``anycubic/anycubicCloud/v1/web/printer/<modelId>/<deviceId>/<type>``.
4. Files go to ``fileUploadurl`` from ``/info`` (multipart, part ``gcode``); the camera is an
   FLV stream on port 18088 after a ``video/startCapture`` command (needs ffmpeg to show).

Kobra 2 series and older Kobra models are not in LAN Mode: use OctoPrint, or Klipper with
the Rinkhals firmware. Protocol notes from the anycubic_ha_local and Rinkhals projects.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import random
import re
import ssl
import string
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx
import paho.mqtt.client as mqtt

from ..i18n import add_translations, tr
from ..models import AdapterError, PrinterState, Status
from .aes import cbc_decrypt
from .base import PrinterAdapter
from .fwutil import find_version, screen_firmware
from .wsbase import clean_host

log = logging.getLogger(__name__)

add_translations("da", {
    "Turn on LAN Mode on the printer (Settings → Network → LAN Mode)":
        "Slå LAN-tilstand til på printeren (Indstillinger → Netværk → LAN-tilstand)",
    "This printer does not offer LAN Mode. Update its firmware, or connect it with OctoPrint.":
        "Denne printer tilbyder ikke LAN-tilstand. Opdatér dens firmware, eller forbind den med OctoPrint.",
    "The printer refused the connection": "Printeren afviste forbindelsen",
    "No Anycubic printer answered at this address": "Ingen Anycubic-printer svarede på den adresse",
    "Upload to the printer failed: {reason}": "Upload til printeren fejlede: {reason}",
    "The printer reports error {code}": "Printeren melder fejl {code}",
})

INFO_PORT = 18910
VIDEO_PORT = 18088
PREFIX = "anycubic/anycubicCloud/v1"

PREPARING = {"preheating", "auto_leveling", "vibrating", "flow_calibrating", "homing", "checking", "downloading"}
PRINTING = {"printing", "resuming", "resumed", "stopping"}
PAUSED = {"pausing", "paused"}
FAILED = {"stoped", "stopped", "failed", "canceled", "cancelled"}
FINISHED = {"finished", "complete", "completed", "done"}


class HandshakeError(AdapterError):
    pass


def sign(token: str, ts: int, nonce: str) -> str:
    first = hashlib.md5(token[:16].encode()).hexdigest()
    return hashlib.md5((first + str(ts) + nonce).encode()).hexdigest()


def decrypt_ctrl(info_b64: str, token: str, reply_token: str) -> dict:
    key = token[16:32].encode()
    iv = reply_token.encode()[:16].ljust(16, b"\0")
    try:
        return json.loads(cbc_decrypt(base64.b64decode(info_b64), key, iv).decode())
    except (ValueError, UnicodeDecodeError) as e:
        raise HandshakeError(tr("The printer refused the connection")) from e


def _same_host(host: str, supplied: str, default_port: int) -> str:
    """The printer's URL moved onto the address the user gave (never trust another host from the device)."""
    p = urlsplit(supplied)
    path = p.path if p.path.startswith("/") else "/" + p.path
    url = f"http://{host}:{p.port or default_port}{path}"
    return f"{url}?{p.query}" if p.query else url


async def get_info(client: httpx.AsyncClient, host: str) -> dict:
    try:
        r = await client.get(f"http://{host}:{INFO_PORT}/info")
        info = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise HandshakeError(tr("No Anycubic printer answered at this address")) from e
    if not isinstance(info, dict):
        raise HandshakeError(tr("No Anycubic printer answered at this address"))
    return info


async def handshake(host: str) -> dict:
    """Returns {broker_host, broker_port, username, password, device_id, model_id, serial, model_name}."""
    async with httpx.AsyncClient(timeout=6.0, trust_env=False, follow_redirects=False) as client:
        info = await get_info(client, host)
        if info.get("ctrlType") == "cloud":
            raise HandshakeError(tr("Turn on LAN Mode on the printer (Settings → Network → LAN Mode)"))
        token, model_id = info.get("token"), info.get("modelId")
        if not (isinstance(token, str) and len(token) >= 32 and info.get("ctrlInfoUrl") and model_id):
            raise HandshakeError(tr("This printer does not offer LAN Mode. Update its firmware, or connect it with OctoPrint."))
        ts = int(time.time() * 1000)
        nonce = "".join(random.choices(string.ascii_letters + string.digits, k=6))
        did = "".join(random.choices(string.ascii_uppercase + string.digits, k=32))
        url = _same_host(host, str(info["ctrlInfoUrl"]), INFO_PORT)
        url += ("&" if "?" in url else "?") + urlencode({"ts": ts, "nonce": nonce, "sign": sign(token, ts, nonce), "did": did})
        try:
            ctrl = (await client.post(url)).json()
        except (httpx.HTTPError, ValueError) as e:
            raise HandshakeError(tr("The printer refused the connection")) from e
    sealed = ctrl.get("data") if isinstance(ctrl, dict) else None
    if ctrl.get("code") != 200 or not isinstance(sealed, dict) or not isinstance(sealed.get("info"), str):
        raise HandshakeError(tr("The printer refused the connection"))
    data = decrypt_ctrl(sealed["info"], token, str(sealed.get("token") or ""))
    m = re.match(r"mqtts?://([^:/]+):(\d+)", str(data.get("broker") or ""))
    if not m or not data.get("username") or not data.get("deviceId"):
        raise HandshakeError(tr("The printer refused the connection"))
    return {"broker_port": int(m.group(2)), "username": data["username"], "password": data.get("password", ""),
            "device_id": str(data["deviceId"]), "model_id": str(model_id), "serial": str(info.get("cn") or ""),
            "model_name": str(info.get("modelName") or "")}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def project_status(p: dict, busy: bool | None) -> Status:
    state = str(p.get("state") or "").lower()
    pause = p.get("pause")
    if pause in (1, 2) or state in PAUSED:
        return Status.PAUSED
    if state in PREPARING:
        return Status.PREPARING
    if state in PRINTING:
        return Status.PRINTING
    if state in FAILED:
        return Status.FAILED
    if state in FINISHED:
        return Status.FINISHED
    return Status.PRINTING if busy else Status.IDLE


def parse_report(raw: dict) -> PrinterState:
    """``raw`` holds the latest ``info`` data merged with ``tempature`` and ``print`` reports."""
    busy = str(raw.get("state") or "").lower() == "busy"
    project = raw.get("project") if isinstance(raw.get("project"), dict) else None
    last = raw.get("last_project") if isinstance(raw.get("last_project"), dict) else None
    temp = raw.get("temp") if isinstance(raw.get("temp"), dict) else {}
    if project:
        status = project_status(project, busy)
        job = project
    elif last and not busy:
        st = project_status(last, False)
        status = st if st in (Status.FINISHED, Status.FAILED) else Status.IDLE
        job = last if status != Status.IDLE else {}
    else:
        status, job = (Status.PREPARING if busy else Status.IDLE), {}
    active = status in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    has_job = status != Status.IDLE and bool(job)
    progress = _num(job.get("progress"))
    if status == Status.FINISHED:
        progress = 100.0
    remain = _num(job.get("remain_time"))
    error = None
    code = raw.get("err_code") or job.get("err_code")
    if code:
        error = tr("The printer reports error {code}", code=code)
    name = job.get("filename") or job.get("name")
    return PrinterState(
        status=status,
        progress=progress if has_job else None,
        remaining_s=int(remain * 60) if active and remain is not None else None,
        job_name=Path(str(name)).stem if has_job and name else None,
        layer=job.get("curr_layer") if has_job else None,
        total_layers=job.get("total_layers") if has_job else None,
        nozzle_temp=_num(temp.get("curr_nozzle_temp")),
        nozzle_target=_num(temp.get("target_nozzle_temp")),
        bed_temp=_num(temp.get("curr_hotbed_temp")),
        bed_target=_num(temp.get("target_hotbed_temp")),
        chamber_temp=_num(temp.get("curr_chamber_temp")) or None,
        error=error,
    )


def merge_report(raw: dict, mtype: str, data: dict, top_state: str | None = None) -> bool:
    """Fold one report into raw. Returns True when the state may have changed."""
    if mtype == "info":
        raw.update(data)
        return True
    if mtype == "tempature" and isinstance(data, dict):  # sic: the printer spells it so
        raw.setdefault("temp", {}).update({k: v for k, v in data.items() if "temp" in k})
        return True
    if mtype == "print" and isinstance(data, dict) and "progress" in data:
        raw["project"] = {**(raw.get("project") or {}), **data}
        return True
    if mtype == "status" and top_state:
        # busy/free flips: the job's own state comes only with the next info report, so wait for that
        raw["state_hint"] = top_state
    return False


class AnycubicAdapter(PrinterAdapter):
    kind = "anycubic"
    accepts = (".gcode",)

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.host = clean_host(config.get("host", ""))
        self.hs: dict | None = None
        self._raw: dict = {}
        self._client: mqtt.Client | None = None
        self._task: asyncio.Task | None = None
        self.connected = asyncio.Event()

    def topic(self, mtype: str) -> str:
        return f"{PREFIX}/web/printer/{self.hs['model_id']}/{self.hs['device_id']}/{mtype}"

    async def _start(self):
        if not self.host:
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("No Anycubic printer answered at this address")))
            return
        self._task = asyncio.create_task(self._run())

    async def _run(self):
        delay = 3
        while True:
            try:
                self.hs = await handshake(self.host)
                break
            except AdapterError as e:
                if self.state.status != Status.OFFLINE or self.state.error != str(e):
                    self.emit(PrinterState(status=Status.OFFLINE, error=str(e)))
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
        hs = self.hs
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"printfarm-{uuid.uuid4().hex[:10]}",
                        protocol=mqtt.MQTTv311)
        c.username_pw_set(hs["username"], hs["password"])
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        c.tls_set_context(ctx)
        c.tls_insecure_set(True)
        c.reconnect_delay_set(min_delay=2, max_delay=30)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        self._client = c
        c.connect_async(self.host, hs["broker_port"], keepalive=30)
        c.loop_start()
        n = 0
        while True:  # ask for the full picture now and then; the printer pushes changes in between
            await asyncio.sleep(10)
            n += 1
            if self.connected.is_set() and n % 3 == 0:
                self._publish("info", "query", None)

    async def stop(self):
        if self._task:
            self._task.cancel()
        if self._client:
            c = self._client
            self._client = None
            await asyncio.to_thread(lambda: (c.disconnect(), c.loop_stop()))

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=tr("The printer refused the connection")))
            return
        client.subscribe(f"{PREFIX}/printer/public/{self.hs['model_id']}/{self.hs['device_id']}/#")
        if self.loop:
            self.loop.call_soon_threadsafe(self.connected.set)
        self._publish("info", "query", None)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self.loop:
            self.loop.call_soon_threadsafe(self.connected.clear)
        self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=tr("No connection to the printer")))

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        parts = msg.topic.split("/")
        mtype = parts[-2] if parts[-1] == "report" and len(parts) >= 2 else data.get("type") or ""
        if self.loop:
            self.loop.call_soon_threadsafe(self._handle, mtype, data)

    def _handle(self, mtype: str, msg: dict):
        data = msg.get("data")
        if mtype == "status" and msg.get("state") and msg.get("state") != self._raw.get("state"):
            try:
                self._publish("info", "query", None)  # ask for the details of the change
            except AdapterError:
                pass
        if merge_report(self._raw, mtype, data if isinstance(data, dict) else {}, msg.get("state")):
            self.emit(parse_report(self._raw))

    def _publish(self, mtype: str, action: str, data):
        if not self._client or not self.hs:
            raise AdapterError(tr("The printer is not connected"))
        payload = {"type": mtype, "action": action, "timestamp": int(time.time() * 1000),
                   "msgid": str(uuid.uuid4()), "data": data}
        self._client.publish(self.topic(mtype), json.dumps(payload))

    async def pause(self):
        self._publish("print", "pause", {"taskid": "-1"})

    async def resume(self):
        self._publish("print", "resume", {"taskid": "-1"})

    async def cancel(self):
        self._publish("print", "stop", {"taskid": "-1"})

    async def start_print(self, path, filename, options):
        if not self.connected.is_set():
            raise AdapterError(tr("The printer is not connected"))
        data = Path(path).read_bytes()
        stored = await self.upload(filename, data)
        self._publish("print", "start", {
            "taskid": str(random.randint(10**8, 10**9 - 1)),
            "filename": stored or filename,
            "filepath": "/",
            "filetype": 1,
            "filesize": len(data),
            "md5": hashlib.md5(data).hexdigest(),
            "ams_settings": {"use_ams": bool(options.get("use_ams", False)), "ams_box_mapping": []},
            "task_settings": {"auto_leveling": 1 if options.get("bed_leveling") else 0, "vibration_compensation": 0,
                              "flow_calibration": 0, "timelapse": {"status": 0}, "ai_settings": {"status": 0}},
        })

    async def upload(self, filename: str, data: bytes) -> str | None:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=900.0), trust_env=False,
                                         follow_redirects=False) as client:
                info = await get_info(client, self.host)
                if not info.get("fileUploadurl"):
                    raise AdapterError(tr("Upload to the printer failed: {reason}", reason="no upload address"))
                url = _same_host(self.host, str(info["fileUploadurl"]), INFO_PORT)
                r = await client.post(url, data={"filename": filename},
                                      files={"gcode": (filename, data, "application/octet-stream")},
                                      headers={"X-File-Length": str(len(data))})
            try:
                answer = r.json()
            except ValueError:
                answer = {}
        except httpx.HTTPError as e:
            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=type(e).__name__)) from e
        code = answer.get("code") if isinstance(answer, dict) else None
        if r.status_code >= 400 or (code not in (None, 0, 200)):
            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=code or r.status_code))
        stored = (answer.get("data") or {}).get("gcode") if isinstance(answer.get("data"), dict) else None
        return stored if isinstance(stored, str) and stored.lower().endswith(".gcode") else None

    async def camera(self) -> dict | None:
        try:
            self._publish("video", "startCapture", None)
        except AdapterError:
            return None
        await asyncio.sleep(1.0)
        return {"url": f"http://{self.host}:{VIDEO_PORT}/flv", "format": "ffmpeg", "label": "Anycubic"}

    # Anycubic printers update from their screen or the Anycubic app (the printer needs internet).
    firmware_method = "screen"
    firmware_checks_online = True

    async def firmware(self):
        ver = find_version(self._raw, self.hs or {})
        if not ver and self.host:
            try:
                async with httpx.AsyncClient(timeout=3, trust_env=False) as c:
                    ver = find_version(await get_info(c, self.host))
            except (AdapterError, httpx.HTTPError):
                pass
        return screen_firmware(ver)

    async def describe(self):
        hs = self.hs or {}
        name = str(self._raw.get("printerName") or "")
        model = (hs.get("model_name") or str(self._raw.get("model") or "")).replace("Anycubic", "").strip()
        return {k: v for k, v in {"name": name, "model": model, "serial": hs.get("serial", "")}.items() if v}


async def identify_anycubic(host: str, client: httpx.AsyncClient | None = None) -> dict | None:
    """Anycubic printers answer GET :18910/info with their model and serial."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=2.5, trust_env=False)
    try:
        r = await client.get(f"http://{host}:{INFO_PORT}/info")
        info = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    finally:
        if own:
            await client.aclose()
    if not isinstance(info, dict) or not (info.get("modelId") or info.get("modelName")):
        return None
    return {"kind": "anycubic", "host": host, "serial": str(info.get("cn") or ""), "name": "",
            "model": str(info.get("modelName") or "").replace("Anycubic", "").strip(),
            "lan_mode": info.get("ctrlType") != "cloud"}
