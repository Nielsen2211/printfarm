"""Elegoo printers over the local network.

Two protocols, picked automatically:

* **SDCP** (Centauri Carbon, Saturn/Mars resin printers and other "SDCP V3" models):
  a WebSocket on port 3030 that pushes status, an HTTP upload on the same port
  (``/uploadFile/upload``, 1 MB chunks) and an MJPEG camera on port 3031. No password.
  Found on the network by a UDP broadcast of ``M99999`` to port 3000.
* **CC2** (Centauri Carbon 2): an MQTT broker on the printer (port 1883, user
  ``elegoo``, password = the access code or ``123456`` when none is set), files by
  ``PUT /upload`` on port 80, camera MJPEG on port 8080. Found by a UDP broadcast
  of ``{"id":0,"method":7000}`` to port 52700.

Elegoo's Klipper printers (Neptune 4, OrangeStorm Giga) use the Klipper adapter.
Protocol notes come from Elegoo's own elegoo-link SDK (Apache-2.0) and the
OpenCentauri documentation.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import socket
import time
import uuid
from pathlib import Path

import httpx
import paho.mqtt.client as mqtt

from ..i18n import add_translations, tr
from ..models import AdapterError, PrinterState, Status
from .base import PrinterAdapter
from .fwutil import find_version, screen_firmware
from .wsbase import WebSocketAdapter, clean_host

log = logging.getLogger(__name__)

add_translations("da", {
    "Elegoo did not accept the command ({code})": "Elegoo-printeren afviste kommandoen ({code})",
    "Upload to the printer failed: {reason}": "Upload til printeren fejlede: {reason}",
    "The printer did not answer": "Printeren svarede ikke",
    "Wrong access code": "Forkert adgangskode",
    "Too many apps are connected to the printer. Close Elegoo Slicer or the app and try again.":
        "Der er for mange apps forbundet til printeren. Luk Elegoo Slicer eller appen, og prøv igen.",
    "The printer reports error {code}": "Printeren melder fejl {code}",
    "The file could not be read by the printer": "Printeren kunne ikke læse filen",
    "The file is not for this printer": "Filen passer ikke til denne printer",
    "Emergency stop on the printer": "Nødstop på printeren",
    "No Elegoo printer answered at this address": "Ingen Elegoo-printer svarede på den adresse",
})

SDCP_PORT = 3030
SDCP_VIDEO_PORT = 3031
SDCP_DISCOVERY_PORT = 3000
CC2_DISCOVERY_PORT = 52700
CC2_MQTT_PORT = 1883
CC2_HTTP_PORT = 80
CC2_VIDEO_PORT = 8080
CC2_DEFAULT_CODE = "123456"
CHUNK = 1024 * 1024

# ----------------------------------------------------------------------------- SDCP status
# CurrentStatus (machine) codes, from elegoo-link's sdcp_machine_status_t.
M_IDLE, M_PRINTING, M_FILE_TRANSFER = 0, 1, 2
# PrintInfo.Status (job) codes, from elegoo-link's sdcp_print_status_t.
P_PAUSED = {5, 6}                       # pausing, paused
P_PREPARING = {1, 10, 11, 15, 16, 17, 18, 19, 20, 21, 22, 23}  # homing, file check, levelling, preheating ...
P_PRINTING = {2, 3, 4, 7, 12, 13}       # (resin: dropping/exposing/lifting), stopping, resuming, printing
P_STOPPED, P_COMPLETE, P_ERROR = 8, 9, 14

PRINT_ERRORS = {
    2: "The file could not be read by the printer",
    3: "The file is not for this printer",
    4: "The file could not be read by the printer",
    5: "The file is not for this printer",
}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _machine_code(raw) -> int:
    codes = raw if isinstance(raw, list) else [raw] if raw is not None else []
    codes = [c for c in codes if isinstance(c, int)]
    if not codes:
        return M_IDLE
    # "file transferring" next to another status: the other one says more
    if codes[0] == M_FILE_TRANSFER and len(codes) > 1:
        return codes[1]
    return codes[0]


def parse_sdcp_status(st: dict) -> PrinterState:
    """Turn an SDCP ``Status`` object into a PrinterState."""
    machine = _machine_code(st.get("CurrentStatus"))
    pi = st.get("PrintInfo") or {}
    job = pi.get("Status")
    job = job if isinstance(job, int) else 0
    fdm = "TempOfNozzle" in st

    if machine == M_PRINTING or (machine != M_IDLE and job in P_PAUSED | P_PRINTING):
        if job in P_PAUSED:
            status = Status.PAUSED
        elif job == P_COMPLETE:
            status = Status.FINISHED
        elif job in (P_STOPPED, P_ERROR):
            status = Status.FAILED
        elif job in P_PRINTING:
            status = Status.PRINTING
        else:
            status = Status.PREPARING
    elif job == P_COMPLETE:
        status = Status.FINISHED
    elif job in (P_STOPPED, P_ERROR):
        status = Status.FAILED
    else:
        status = Status.IDLE  # idle, or busy with something that is not a print (homing, levelling, ...)

    active = status in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    has_job = status != Status.IDLE
    cur, tot = pi.get("CurrentLayer"), pi.get("TotalLayer")
    progress = _num(pi.get("Progress"))
    if progress is None and isinstance(cur, int) and isinstance(tot, int) and tot > 0:
        progress = round(cur / tot * 100, 1)
    if status == Status.FINISHED:
        progress = 100.0
    remaining = None
    ct, tt = _num(pi.get("CurrentTicks")), _num(pi.get("TotalTicks"))
    if active and ct is not None and tt and tt >= ct:
        left = tt - ct
        remaining = int(left if fdm else left / 1000)  # FDM firmware counts seconds, resin milliseconds
    error = None
    err_no = pi.get("ErrorNumber") or 0
    if err_no and status in (Status.FAILED, Status.PAUSED, Status.ERROR):
        error = tr(PRINT_ERRORS.get(err_no, "The printer reports error {code}"), code=err_no)
    name = pi.get("Filename") or None
    if name:
        name = Path(str(name)).stem
    return PrinterState(
        status=status,
        progress=progress if has_job else None,
        remaining_s=remaining,
        job_name=name if has_job else None,
        layer=cur if has_job else None,
        total_layers=tot if has_job else None,
        nozzle_temp=_num(st.get("TempOfNozzle")),
        nozzle_target=_num(st.get("TempTargetNozzle")),
        bed_temp=_num(st.get("TempOfHotbed")),
        bed_target=_num(st.get("TempTargetHotbed")),
        chamber_temp=_num(st.get("TempOfBox")) or None,
        error=error,
        extra={"elegoo_task": pi.get("TaskId")} if pi.get("TaskId") else {},
    )


# ----------------------------------------------------------------------------- CC2 status
CC2_PREPARING_SUB = {1045, 1096, 1405, 1906, 2801, 2802, 2901, 2902}
CC2_PAUSED_SUB = {2501, 2502, 2505}
CC2_STOPPED_SUB = {2504}
CC2_DONE_SUB = {2077}
KLIPPER_END = {"complete": Status.FINISHED, "cancelled": Status.FAILED, "error": Status.FAILED}


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


def parse_cc2_status(s: dict) -> PrinterState:
    """Turn the merged CC2 status (result of method 1002 plus 6000 deltas) into a PrinterState."""
    ms = s.get("machine_status") or {}
    ps = s.get("print_status") or {}
    code, sub = ms.get("status"), ms.get("sub_status") or 0
    klipper = str(ps.get("state") or "")
    error = None
    if code == 2:
        if sub in CC2_PAUSED_SUB or klipper == "paused":
            status = Status.PAUSED
        elif sub in CC2_STOPPED_SUB:
            status = Status.FAILED
        elif sub in CC2_DONE_SUB:
            status = Status.FINISHED
        elif sub in CC2_PREPARING_SUB:
            status = Status.PREPARING
        else:
            status = Status.PRINTING
    elif code == 14:
        status, error = Status.ERROR, tr("Emergency stop on the printer")
    elif code == 15:
        status = Status.PAUSED
    else:
        status = KLIPPER_END.get(klipper, Status.IDLE) if ps.get("filename") else Status.IDLE
    if klipper == "error" and ps.get("message"):
        error = str(ps["message"])
    exc = ms.get("exception_status") or []
    if exc and not error:
        error = tr("The printer reports error {code}", code=", ".join(str(e) for e in exc[:3]))
        if status == Status.IDLE:
            status = Status.ERROR
    active = status in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    has_job = status not in (Status.IDLE, Status.ERROR) or bool(ps.get("filename") and active)
    progress = _num(ps.get("progress"))
    if progress is None:
        progress = _num(ms.get("progress"))
    if status == Status.FINISHED:
        progress = 100.0
    ext, bed = s.get("extruder") or {}, s.get("heater_bed") or {}
    chamber = (s.get("ztemperature_sensor") or {}).get("temperature")
    remaining = ps.get("remaining_time_sec")
    return PrinterState(
        status=status,
        progress=progress if has_job else None,
        remaining_s=int(remaining) if active and isinstance(remaining, (int, float)) else None,
        job_name=Path(str(ps["filename"])).stem if has_job and ps.get("filename") else None,
        layer=ps.get("current_layer") if has_job else None,
        total_layers=ps.get("total_layer") if has_job else None,
        nozzle_temp=_num(ext.get("temperature")),
        nozzle_target=_num(ext.get("target")),
        bed_temp=_num(bed.get("temperature")),
        bed_target=_num(bed.get("target")),
        chamber_temp=_num(chamber) or None,
        error=error,
    )


# ----------------------------------------------------------------------------- discovery
def parse_sdcp_hello(data: bytes, addr: str) -> dict | None:
    """Answer to the M99999 broadcast: {"Id":..,"Data":{"Name","MachineName","MainboardIP","MainboardID",...}}."""
    try:
        msg = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return None
    d = msg.get("Data") if isinstance(msg, dict) else None
    if isinstance(d, dict) and isinstance(d.get("Attributes"), dict):  # some firmware nests it
        d = d["Attributes"]
    if not isinstance(d, dict) or not (d.get("MainboardID") or d.get("MachineName")):
        return None
    model = str(d.get("MachineName") or "").strip()
    brand = str(d.get("BrandName") or "ELEGOO")
    if "elegoo" not in (brand + model + str(d.get("Name", ""))).lower() and not d.get("ProtocolVersion"):
        return None
    return {"kind": "elegoo", "host": d.get("MainboardIP") or addr, "serial": str(d.get("MainboardID") or ""),
            "name": str(d.get("Name") or ""), "model": model.replace("ELEGOO", "").replace("Elegoo", "").strip(),
            "protocol": "sdcp"}


def parse_cc2_hello(data: bytes, addr: str) -> dict | None:
    """Answer to the CC2 broadcast: {"id":0,"result":{"host_name","machine_model","sn","token_status","lan_status"}}."""
    try:
        msg = json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return None
    r = msg.get("result") if isinstance(msg, dict) else None
    if not isinstance(r, dict) or not r.get("sn"):
        return None
    return {"kind": "elegoo", "host": addr, "serial": str(r["sn"]), "name": str(r.get("host_name") or ""),
            "model": str(r.get("machine_model") or "Centauri Carbon 2").replace("ELEGOO", "").strip(),
            "protocol": "cc2", "needs_code": bool(r.get("token_status")), "lan_only": bool(r.get("lan_status"))}


class _Collector(asyncio.DatagramProtocol):
    def __init__(self, parse):
        self.parse = parse
        self.found: dict[str, dict] = {}

    def datagram_received(self, data, addr):
        item = self.parse(data, addr[0])
        if item:
            self.found[item.get("serial") or item["host"]] = item


async def udp_ask(targets: list[str], port: int, payload: bytes, parse, seconds: float) -> list[dict]:
    """Send payload to each target (an IP or a broadcast address) and collect parsed answers."""
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", 0))
    tr_, proto = await loop.create_datagram_endpoint(lambda: _Collector(parse), sock=sock)
    try:
        for _ in range(2):  # UDP may be dropped; ask twice
            for t in targets:
                try:
                    tr_.sendto(payload, (t, port))
                except OSError as e:
                    log.debug("udp send to %s:%s failed: %s", t, port, e)
            await asyncio.sleep(seconds / 2)
    finally:
        tr_.close()
    return list(proto.found.values())


SDCP_HELLO = b"M99999"
CC2_HELLO = json.dumps({"id": 0, "method": 7000}).encode()


async def find_elegoo(seconds: float = 3.0, targets: list[str] | None = None) -> list[dict]:
    """Broadcast both Elegoo discovery messages (or ask the given hosts) and return what answered."""
    targets = targets or ["255.255.255.255"]
    a, b = await asyncio.gather(
        udp_ask(targets, SDCP_DISCOVERY_PORT, SDCP_HELLO, parse_sdcp_hello, seconds),
        udp_ask(targets, CC2_DISCOVERY_PORT, CC2_HELLO, parse_cc2_hello, seconds),
    )
    return a + b


async def _port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    return True


async def identify_elegoo(host: str) -> dict | None:
    """Is there an Elegoo printer at host? Asks it directly, then falls back to its ports."""
    host = clean_host(host)
    found = await find_elegoo(1.6, [host])
    if found:
        f = found[0]
        f["host"] = host
        return f
    sdcp = await _port_open(host, SDCP_PORT)
    # an open port alone is no proof; for SDCP the WebSocket must answer too
    if sdcp and await _sdcp_ws_answers(host):
        return {"kind": "elegoo", "host": host, "serial": "", "name": "", "model": "", "protocol": "sdcp"}
    return None


async def _sdcp_ws_answers(host: str) -> bool:
    from websockets.asyncio.client import connect
    try:
        async with connect(f"ws://{host}:{SDCP_PORT}/websocket", open_timeout=2, proxy=None):
            return True
    except Exception:  # noqa: BLE001
        return False


# ----------------------------------------------------------------------------- SDCP adapter
class SdcpAdapter(WebSocketAdapter):
    kind = "elegoo_sdcp"
    accepts = (".gcode",)
    ping_interval = 20.0
    tick_s = 5.0

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.mainboard = str(config.get("serial") or config.get("mainboard_id") or "")
        self.attributes: dict = {}
        self._waiting: dict[str, asyncio.Future] = {}

    def ws_url(self):
        return f"ws://{self.host}:{SDCP_PORT}/websocket"

    async def prepare(self):
        if not self.mainboard:
            found = await find_elegoo(1.6, [self.host])
            for f in found:
                if f.get("protocol") == "sdcp" and f.get("serial"):
                    self.mainboard = f["serial"]
                    self.attributes.setdefault("Name", f.get("name"))
                    self.attributes.setdefault("MachineName", f.get("model"))

    def request(self, cmd: int, data: dict | None = None) -> tuple[str, dict]:
        rid = uuid.uuid4().hex
        return rid, {
            "Id": uuid.uuid4().hex,
            "Data": {"Cmd": cmd, "Data": data or {}, "RequestID": rid, "MainboardID": self.mainboard,
                     "TimeStamp": int(time.time()), "From": 1},
            "Topic": f"sdcp/request/{self.mainboard}",
        }

    async def command(self, cmd: int, data: dict | None = None, wait: float = 0) -> dict:
        rid, msg = self.request(cmd, data)
        fut = None
        if wait:
            fut = asyncio.get_running_loop().create_future()
            self._waiting[rid] = fut
        try:
            await self.send_json(msg)
            if not fut:
                return {}
            try:
                return await asyncio.wait_for(fut, wait)
            except asyncio.TimeoutError:
                raise AdapterError(tr("The printer did not answer")) from None
        finally:
            self._waiting.pop(rid, None)

    async def on_open(self):
        await self.command(1)  # attributes
        await self.command(0)  # status

    async def on_tick(self):
        await self.command(0)

    def on_message(self, text):
        if text in ("pong", "ping"):
            return
        msg = json.loads(text)
        if not isinstance(msg, dict):
            return
        if not self.mainboard and msg.get("MainboardID"):
            self.mainboard = str(msg["MainboardID"])
        if isinstance(msg.get("Attributes"), dict):
            self.attributes.update(msg["Attributes"])
            if not self.mainboard and msg["Attributes"].get("MainboardID"):
                self.mainboard = str(msg["Attributes"]["MainboardID"])
        if isinstance(msg.get("Status"), dict):
            self.emit(parse_sdcp_status(msg["Status"]))
        data = msg.get("Data")
        if isinstance(data, dict) and data.get("RequestID"):
            fut = self._waiting.get(data["RequestID"])
            if fut and not fut.done():
                fut.set_result(data.get("Data") or {})

    async def _ack(self, cmd: int, data: dict | None = None):
        res = await self.command(cmd, data, wait=8)
        ack = res.get("Ack", 0)
        if ack:
            raise AdapterError(tr("Elegoo did not accept the command ({code})", code=ack))
        return res

    async def pause(self):
        await self._ack(129)

    async def resume(self):
        await self._ack(131)

    async def cancel(self):
        await self._ack(130)

    async def start_print(self, path, filename, options):
        if not self.connected.is_set():
            raise AdapterError(tr("The printer is not connected"))
        await self.upload(path, filename)
        await self._ack(128, {"Filename": filename, "StartLayer": 0,
                              "Calibration_switch": 1 if options.get("bed_leveling", True) else 0,
                              "PrintPlatformType": int(options.get("plate_type", 0)),
                              "Tlp_Switch": 1 if options.get("timelapse") else 0, "slot_map": []})

    async def upload(self, path: Path, filename: str):
        md5 = hashlib.md5()
        size = 0
        with open(path, "rb") as fh:
            while chunk := fh.read(CHUNK):
                md5.update(chunk)
                size += len(chunk)
        digest, uid = md5.hexdigest(), uuid.uuid4().hex
        url = f"http://{self.host}:{SDCP_PORT}/uploadFile/upload"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=180.0), trust_env=False) as client:
                with open(path, "rb") as fh:
                    offset = 0
                    while chunk := fh.read(CHUNK):
                        r = await client.post(url, data={"Check": "1", "S-File-MD5": digest, "Offset": str(offset),
                                                         "Uuid": uid, "TotalSize": str(size)},
                                              files={"File": (filename, chunk, "application/octet-stream")})
                        body = r.json() if r.headers.get("content-type", "").startswith("application/json") or r.text.startswith("{") else {}
                        if r.status_code >= 400 or body.get("success") is False or body.get("code") not in (None, "000000", 0):
                            raise AdapterError(tr("Upload to the printer failed: {reason}",
                                                  reason=body.get("messages") or body.get("code") or r.status_code))
                        offset += len(chunk)
        except httpx.HTTPError as e:
            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=type(e).__name__)) from e

    async def camera(self) -> dict | None:
        """Turn the video stream on (Cmd 386) and return its MJPEG address."""
        try:
            res = await self.command(386, {"Enable": 1}, wait=5)
        except AdapterError:
            res = {}
        url = str(res.get("VideoUrl") or "").strip()
        if url and not url.startswith("http"):
            url = "http://" + url
        return {"url": url or f"http://{self.host}:{SDCP_VIDEO_PORT}/video", "format": "mjpeg", "label": "Elegoo"}

    async def describe(self):
        a = self.attributes
        model = str(a.get("MachineName") or "").replace("ELEGOO", "").replace("Elegoo", "").strip()
        return {k: v for k, v in {"name": a.get("Name") or "", "model": model, "serial": self.mainboard,
                                  "protocol": "sdcp"}.items() if v}


# ----------------------------------------------------------------------------- CC2 adapter
def cc2_client_id() -> str:
    return f"0cli{format(int(time.time() * 1000), 'x')[-5:]}{format(random.randint(0, 4095), 'x')}"[:10]


class Cc2Adapter(PrinterAdapter):
    kind = "elegoo_cc2"
    accepts = (".gcode",)
    secret_keys = ("access_code",)

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.host = clean_host(config.get("host", ""))
        self.serial = str(config.get("serial") or "")
        self.code = str(config.get("access_code") or "").strip() or CC2_DEFAULT_CODE
        self.client_id = cc2_client_id()
        self.request_id = uuid.uuid4().hex + format(int(time.time() * 1000), "x")
        self._raw: dict = {}
        self._client: mqtt.Client | None = None
        self._req = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._task: asyncio.Task | None = None
        self.registered = asyncio.Event()
        self.attributes: dict = {}

    async def _start(self):
        if not self.host:
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("Missing address")))
            return
        if not self.serial:
            for f in await find_elegoo(1.6, [self.host]):
                if f.get("protocol") == "cc2":
                    self.serial = f["serial"]
                    self.attributes.setdefault("hostname", f.get("name"))
                    self.attributes.setdefault("machine_model", f.get("model"))
        if not self.serial:
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("No Elegoo printer answered at this address")))
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id, protocol=mqtt.MQTTv311)
        c.username_pw_set("elegoo", self.code)
        c.reconnect_delay_set(min_delay=2, max_delay=30)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        self._client = c
        c.connect_async(self.host, CC2_MQTT_PORT, keepalive=60)
        c.loop_start()
        self._task = asyncio.create_task(self._heartbeat())

    async def stop(self):
        if self._task:
            self._task.cancel()
        if self._client:
            c = self._client
            self._client = None
            await asyncio.to_thread(lambda: (c.disconnect(), c.loop_stop()))

    def _base(self) -> str:
        return f"elegoo/{self.serial}"

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            msg = tr("Wrong access code") if reason_code.value in (4, 5, 134, 135) else str(reason_code)
            self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=msg))
            return
        b = self._base()
        client.subscribe([(f"{b}/{self.request_id}/register_response", 0), (f"{b}/api_status", 0),
                          (f"{b}/{self.client_id}/api_response", 0)])
        client.publish(f"{b}/api_register", json.dumps({"client_id": self.client_id, "request_id": self.request_id}))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self.loop:
            self.loop.call_soon_threadsafe(self.registered.clear)
        self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=tr("No connection to the printer")))

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        if self.loop:
            self.loop.call_soon_threadsafe(self._handle, msg.topic, data)

    def _handle(self, topic: str, data: dict):
        if not isinstance(data, dict):
            return
        if topic.endswith("/register_response"):
            err = str(data.get("error") or "")
            if err == "ok":
                self.registered.set()
                asyncio.ensure_future(self._after_register())
            elif "too many" in err:
                self.emit(PrinterState(status=Status.OFFLINE, error=tr(
                    "Too many apps are connected to the printer. Close Elegoo Slicer or the app and try again.")))
            return
        if data.get("type") == "PONG":
            return
        method = data.get("method")
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        if topic.endswith("/api_response"):
            fut = self._waiting.get(data.get("id"))
            if fut and not fut.done():
                fut.set_result(result)
            if method == 1002 and "machine_status" in result:
                self._raw = result
                self.emit(parse_cc2_status(self._raw))
            elif method == 1001:
                self.attributes.update(result)
            return
        if method == 6000:
            _deep_merge(self._raw, result)
            if "machine_status" in self._raw:
                self.emit(parse_cc2_status(self._raw))
        elif method == 6008:
            self.attributes.update(result)

    async def _after_register(self):
        try:
            await self.command(1001)
            await self.command(1002)
        except AdapterError:
            pass

    async def _heartbeat(self):
        n = 0
        while True:
            await asyncio.sleep(10)
            n += 1
            if self._client and self.registered.is_set():
                self._client.publish(f"{self._base()}/{self.client_id}/api_request", json.dumps({"type": "PING"}))
                if n % 30 == 0:  # a full status now and then, in case a delta was missed
                    try:
                        await self.command(1002)
                    except AdapterError:
                        pass

    async def command(self, method: int, params: dict | None = None, wait: float = 10) -> dict:
        if not self._client or not self.registered.is_set():
            raise AdapterError(tr("The printer is not connected"))
        self._req += 1
        rid = self._req
        fut = asyncio.get_running_loop().create_future()
        self._waiting[rid] = fut
        try:
            self._client.publish(f"{self._base()}/{self.client_id}/api_request",
                                 json.dumps({"id": rid, "method": method, "params": params or {}}))
            try:
                return await asyncio.wait_for(fut, wait)
            except asyncio.TimeoutError:
                raise AdapterError(tr("The printer did not answer")) from None
        finally:
            self._waiting.pop(rid, None)

    async def _ok(self, method: int, params: dict | None = None):
        res = await self.command(method, params)
        code = res.get("error_code", 0)
        if code:
            raise AdapterError(tr("Elegoo did not accept the command ({code})", code=code))

    async def pause(self):
        await self._ok(1021)

    async def resume(self):
        await self._ok(1023)

    async def cancel(self):
        await self._ok(1022)

    async def start_print(self, path, filename, options):
        if not self.registered.is_set():
            raise AdapterError(tr("The printer is not connected"))
        await self.upload(path, filename)
        await self._ok(1020, {"storage_media": "local", "filename": filename,
                              "config": {"slot_map": [], "printer_check": bool(options.get("bed_leveling", True)),
                                         "delay_video": bool(options.get("timelapse", False)),
                                         "print_layout": "A"}})

    async def upload(self, path: Path, filename: str):
        md5 = hashlib.md5()
        size = 0
        with open(path, "rb") as fh:
            while chunk := fh.read(CHUNK):
                md5.update(chunk)
                size += len(chunk)
        try:
            # One kept-alive connection for all chunks: the printer answers 429 to a new connection per chunk.
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=180.0), trust_env=False) as client:
                with open(path, "rb") as fh:
                    offset = 0
                    while chunk := fh.read(CHUNK):
                        end = offset + len(chunk) - 1
                        r = await client.put(f"http://{self.host}:{CC2_HTTP_PORT}/upload", content=chunk, headers={
                            "Content-Type": "application/octet-stream", "Content-Range": f"bytes {offset}-{end}/{size}",
                            "X-File-Name": filename, "X-File-MD5": md5.hexdigest(), "X-Token": self.code})
                        try:
                            body = r.json()
                        except ValueError:
                            body = {}
                        code = body.get("error_code", 0) if isinstance(body, dict) else 0
                        if r.status_code >= 400 or code:
                            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=code or r.status_code))
                        offset += len(chunk)
        except httpx.HTTPError as e:
            raise AdapterError(tr("Upload to the printer failed: {reason}", reason=type(e).__name__)) from e

    async def camera(self) -> dict | None:
        return {"url": f"http://{self.host}:{CC2_VIDEO_PORT}/", "format": "mjpeg", "label": "Elegoo"}

    async def describe(self):
        a = self.attributes
        return {k: v for k, v in {"name": a.get("hostname") or "",
                                  "model": str(a.get("machine_model") or "Centauri Carbon 2").replace("ELEGOO", "").strip(),
                                  "serial": self.serial, "protocol": "cc2"}.items() if v}


# ----------------------------------------------------------------------------- the adapter users see
class ElegooAdapter(PrinterAdapter):
    """One printer type in the UI; picks SDCP or CC2 from what the printer answers."""

    kind = "elegoo"
    accepts = (".gcode",)
    secret_keys = ("access_code",)

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.inner: PrinterAdapter | None = None

    async def _detect(self) -> str:
        proto = str(self.config.get("protocol") or "")
        if proto in ("sdcp", "cc2"):
            return proto
        host = clean_host(self.config.get("host", ""))
        if not host:
            return "sdcp"
        for f in await find_elegoo(1.6, [host]):
            if f.get("serial") and not self.config.get("serial"):
                self.config["serial"] = f["serial"]
            return f["protocol"]
        sdcp, cc2 = await asyncio.gather(_port_open(host, SDCP_PORT), _port_open(host, CC2_MQTT_PORT))
        return "cc2" if cc2 and not sdcp else "sdcp"

    async def _start(self):
        proto = await self._detect()
        cls = Cc2Adapter if proto == "cc2" else SdcpAdapter
        self.inner = cls(self.config, self._relay)
        await self.inner.start()

    def _relay(self, state: PrinterState):
        self.emit(state)

    async def stop(self):
        if self.inner:
            await self.inner.stop()

    def _need(self) -> PrinterAdapter:
        if not self.inner:
            raise AdapterError(tr("The printer is not connected"))
        return self.inner

    async def pause(self):
        await self._need().pause()

    async def resume(self):
        await self._need().resume()

    async def cancel(self):
        await self._need().cancel()

    async def start_print(self, path, filename, options):
        await self._need().start_print(path, filename, options)

    async def describe(self):
        return await self.inner.describe() if self.inner else {}

    # Elegoo printers update from their own screen (Settings → About/Update) and need internet for it.
    firmware_method = "screen"
    firmware_checks_online = True

    async def firmware(self):
        inner = self._need()
        return screen_firmware(find_version(getattr(inner, "attributes", {}), getattr(inner, "_raw", {})))

    async def camera(self) -> dict | None:
        """Where the printer's own camera can be seen: {"url", "format": mjpeg|ffmpeg|webpage, "label"}."""
        return await self.inner.camera() if self.inner and hasattr(self.inner, "camera") else None
