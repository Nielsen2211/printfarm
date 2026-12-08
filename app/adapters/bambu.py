"""Bambu Lab printers over the local network (LAN mode).

The printer runs an MQTT broker on port 8883 (TLS, user ``bblp``, password =
the printer's access code) and an implicit-TLS FTP server on port 990 for files.
Newer firmware only allows this when *LAN Only Mode* and *Developer Mode* are
switched on in the printer's network settings.
"""
from __future__ import annotations

import asyncio
import ftplib
import json
import logging
import ssl
import time
import uuid
from pathlib import Path

import paho.mqtt.client as mqtt

from ..models import AdapterError, PrinterState, Status
from .base import PrinterAdapter
from ..i18n import default_language, tr
from .bambu_errors import explain_report

log = logging.getLogger(__name__)

GCODE_STATES = {
    "IDLE": Status.IDLE,
    "PREPARE": Status.PREPARING,
    "SLICING": Status.PREPARING,
    "INIT": Status.PREPARING,
    "RUNNING": Status.PRINTING,
    "PAUSE": Status.PAUSED,
    "FINISH": Status.FINISHED,
    "FAILED": Status.FAILED,
}

PUSHALL_INTERVAL_S = 300  # Bambu asks clients not to request full status more often


def _deep_merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v
    return dst


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_report(p: dict, model: str | None = None) -> PrinterState:
    """Turn the merged ``print`` object of a Bambu report into a PrinterState.

    Error and HMS codes are explained in plain words (``alerts``); ``error`` is the worst one's title.
    A notice such as "print cancelled" or "can't reach Bambu's cloud" doesn't put the printer in error.
    """
    status = GCODE_STATES.get(str(p.get("gcode_state", "")).upper(), Status.IDLE)
    alerts = explain_report(p, model)
    error = None
    real = [a for a in alerts if not a["harmless"]]
    if real:
        error = real[0].get(default_language(), real[0]["en"])["title"]
        if any(a["kind"] == "error" for a in real) and status not in (Status.FAILED, Status.PAUSED):
            status = Status.ERROR

    progress = _num(p.get("mc_percent"))
    remaining = _num(p.get("mc_remaining_time"))
    ams, units = [], []
    for unit in (p.get("ams") or {}).get("ams") or []:
        # every AMS (AMS, AMS 2 Pro, AMS Lite: 4 slots; AMS HT: 1), also with empty slots, so Spoolmill knows how many there are
        units.append({"unit": int(unit.get("id", 0)), "slots": len(unit.get("tray") or []) or 4})
        for tray in unit.get("tray") or []:
            if not tray.get("tray_type"):
                continue
            ams.append({
                "unit": int(unit.get("id", 0)),
                "slot": int(tray.get("id", 0)),
                "type": tray.get("tray_type"),
                "name": tray.get("tray_sub_brands") or "",     # Bambu's own spools (RFID): "PLA Basic"
                "color": "#" + str(tray.get("tray_color", "FFFFFFFF"))[:6],
                "remain": tray.get("remain"),
            })
    active = status in (Status.PRINTING, Status.PAUSED, Status.PREPARING)
    extra: dict = {"ams": ams} if ams else {}
    if units:
        extra["ams_units"] = units
    rtsp = (p.get("ipcam") or {}).get("rtsp_url")
    if rtsp:  # camera kind: an rtsps:// address (X1/H2/P2S), or "disable" when LAN liveview is off
        extra["rtsp_url"] = rtsp
    return PrinterState(
        status=status,
        progress=progress,
        remaining_s=int(remaining * 60) if remaining is not None and active else None,
        job_name=p.get("subtask_name") or p.get("gcode_file") or None,
        layer=p.get("layer_num"),
        total_layers=p.get("total_layer_num"),
        nozzle_temp=_num(p.get("nozzle_temper")),
        nozzle_target=_num(p.get("nozzle_target_temper")),
        bed_temp=_num(p.get("bed_temper")),
        bed_target=_num(p.get("bed_target_temper")),
        chamber_temp=_num(p.get("chamber_temper")),
        error=error,
        alerts=alerts,
        extra=extra,
    )


def module_label(name: str) -> str | None:
    """Bambu's module names in ``get_version`` → what to call them; None for parts we don't list."""
    if name == "ota":
        return "Printer"
    for prefix, label in (("ams/", "AMS"), ("n3f/", "AMS 2 Pro"), ("n3s/", "AMS HT"), ("ams_f1/", "AMS lite")):
        if name.startswith(prefix):
            n = name[len(prefix):]
            return f"{label} {int(n) + 1 if n.isdigit() and int(n) < 100 else n}".strip()
    return None


def parse_versions(modules: list, upgrade_state: dict | None = None) -> dict:
    """``get_version`` modules (+ ``upgrade_state.new_ver_list`` when the printer knows of an update) → components."""
    new = {}
    for m in (upgrade_state or {}).get("new_ver_list") or []:
        if isinstance(m, dict) and m.get("name") and m.get("new_ver"):
            new[str(m["name"])] = str(m["new_ver"])
    comps = []
    for m in modules or []:
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or "")
        label = module_label(name)
        ver = str(m.get("sw_ver") or "")
        if not label or not ver:
            continue
        latest = new.get(name)
        comps.append({"id": name, "name": label, "version": ver, "latest": latest,
                      "update": (latest != ver) if latest else None, "can_install": False, "note": ""})
    comps.sort(key=lambda c: (c["id"] != "ota", c["name"]))
    return {"components": comps, "busy": False}


# First characters of the serial number → model (fallback when discovery gave no model).
SERIAL_MODELS = {"00M": "X1C", "00W": "X1", "03W": "X1E", "01S": "P1P", "01P": "P1S", "030": "A1 mini", "039": "A1"}


def model_from_serial(serial: str) -> str:
    return SERIAL_MODELS.get((serial or "")[:3].upper(), "")


class ImplicitFTPTLS(ftplib.FTP_TLS):
    """FTPS with implicit TLS (port 990) and TLS session reuse, as Bambu needs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value, server_hostname=self.host)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size

    def storbinary(self, cmd, fp, blocksize=32768, callback=None, rest=None):
        # Same as ftplib's, minus conn.unwrap(): Bambu printers hang on it.
        self.voidcmd("TYPE I")
        with self.transfercmd(cmd, rest) as conn:
            while buf := fp.read(blocksize):
                conn.sendall(buf)
                if callback:
                    callback(buf)
        return self.voidresp()


def _insecure_context() -> ssl.SSLContext:
    # The printer uses a self-signed certificate on the local network.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class BambuAdapter(PrinterAdapter):
    kind = "bambu"
    accepts = (".3mf", ".gcode")
    capabilities = PrinterAdapter.capabilities | {"gcode"}
    secret_keys = ("access_code",)

    def __init__(self, config, on_update):
        super().__init__(config, on_update)
        self.host = config.get("host", "").strip()
        self.serial = config.get("serial", "").strip().upper()
        self.code = config.get("access_code", "").strip()
        self._raw: dict = {}
        self._client: mqtt.Client | None = None
        self._last_pushall = 0.0
        self._seq = 0
        self._task: asyncio.Task | None = None
        self._modules: list = []
        self._modules_at = 0.0
        self._versions_event: asyncio.Event | None = None

    # ---- connection -------------------------------------------------
    async def _start(self):
        if not (self.host and self.serial and self.code):
            self.emit(PrinterState(status=Status.OFFLINE, error=tr("Missing IP, serial number or access code")))
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"spoolmill-{uuid.uuid4().hex[:8]}",
                        protocol=mqtt.MQTTv311)
        c.username_pw_set("bblp", self.code)
        c.tls_set_context(_insecure_context())
        c.tls_insecure_set(True)
        c.reconnect_delay_set(min_delay=2, max_delay=30)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        self._client = c
        c.connect_async(self.host, 8883, keepalive=30)
        c.loop_start()
        self._task = asyncio.create_task(self._keepalive())

    async def stop(self):
        if self._task:
            self._task.cancel()
        if self._client:
            c = self._client
            self._client = None
            await asyncio.to_thread(lambda: (c.disconnect(), c.loop_stop()))

    async def _keepalive(self):
        while True:
            await asyncio.sleep(30)
            if self._client and self._client.is_connected() and time.time() - self._last_pushall > PUSHALL_INTERVAL_S:
                self._pushall()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            msg = tr("Wrong access code") if reason_code.value in (4, 5, 134, 135) else tr("Connection refused ({code})", code=reason_code)
            self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=msg))
            return
        client.subscribe(f"device/{self.serial}/report")
        self._pushall()
        self._ask_versions()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.emit_threadsafe(PrinterState(status=Status.OFFLINE, error=tr("No connection to the printer")))

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        info = data.get("info")
        if isinstance(info, dict) and info.get("command") == "get_version" and isinstance(info.get("module"), list):
            self._modules, self._modules_at = info["module"], time.time()
            if self.loop and self._versions_event:
                self.loop.call_soon_threadsafe(self._versions_event.set)
        if "print" not in data:
            return
        _deep_merge(self._raw, data["print"])
        self.emit_threadsafe(parse_report(self._raw, model_from_serial(self.serial)))

    async def describe(self):
        return {"model": model_from_serial(self.serial)}

    # ---- firmware -------------------------------------------------------
    # In LAN mode Bambu printers don't get updates over the air. The offline package from Bambu's
    # download page goes on the SD card (USB stick on H2/P2), and the owner starts it on the screen.
    firmware_method = "storage"

    def _ask_versions(self):
        try:
            self._publish({"info": {"command": "get_version"}})
        except AdapterError:
            pass

    async def firmware(self):
        if not self._client or not self._client.is_connected():
            raise AdapterError(tr("The printer isn't connected"))
        if not self._modules or time.time() - self._modules_at > 600:
            self._versions_event = asyncio.Event()
            self._ask_versions()
            try:
                await asyncio.wait_for(self._versions_event.wait(), 8)
            except asyncio.TimeoutError:
                if not self._modules:
                    raise AdapterError(tr("The printer didn't say which firmware it has"))
        return parse_versions(self._modules, self._raw.get("upgrade_state"))

    async def refresh_firmware(self):
        self._modules_at = 0.0

    async def put_firmware_file(self, path: Path, filename: str) -> str:
        if self.state.status in (Status.PRINTING, Status.PAUSED, Status.PREPARING):
            raise AdapterError(tr("The printer is busy"))
        await asyncio.to_thread(self._upload, path, filename)
        return "sd"

    # ---- commands -----------------------------------------------------
    def _publish(self, payload: dict):
        if not self._client or not self._client.is_connected():
            raise AdapterError(tr("The printer isn't connected"))
        self._seq += 1
        for v in payload.values():
            v.setdefault("sequence_id", str(self._seq))
        self._client.publish(f"device/{self.serial}/request", json.dumps(payload))

    def _pushall(self):
        self._last_pushall = time.time()
        try:
            self._publish({"pushing": {"command": "pushall", "version": 1, "push_target": 1}})
        except AdapterError:
            pass

    async def pause(self):
        self._publish({"print": {"command": "pause"}})

    async def resume(self):
        self._publish({"print": {"command": "resume"}})

    async def cancel(self):
        self._publish({"print": {"command": "stop"}})

    async def send_gcode(self, script: str):
        self._publish({"print": {"command": "gcode_line", "param": script.strip() + "\n"}})

    async def start_print(self, path: Path, filename: str, options: dict):
        if not self._client or not self._client.is_connected():
            raise AdapterError(tr("The printer isn't connected"))
        await asyncio.to_thread(self._upload, path, filename)
        if filename.lower().endswith(".gcode"):
            self._publish({"print": {"command": "gcode_file", "param": f"/sdcard/{filename}"}})
            return
        plate = int(options.get("plate", 1))
        use_ams = bool(options.get("use_ams", True))
        self._publish({"print": {
            "command": "project_file",
            "param": f"Metadata/plate_{plate}.gcode",
            "url": f"file:///sdcard/{filename}",
            "subtask_name": Path(filename).stem,
            "md5": "",
            "profile_id": "0", "project_id": "0", "subtask_id": "0", "task_id": "0",
            "timelapse": bool(options.get("timelapse", False)),
            "bed_leveling": bool(options.get("bed_leveling", True)),
            "flow_cali": False,
            "vibration_cali": False,
            "layer_inspect": False,
            "use_ams": use_ams,
            "ams_mapping": options.get("ams_mapping") or [0],
        }})

    def _upload(self, path: Path, filename: str):
        ftp = ImplicitFTPTLS(context=_insecure_context(), timeout=30)
        try:
            ftp.connect(self.host, 990)
            ftp.login("bblp", self.code)
            ftp.prot_p()
            with open(path, "rb") as fh:
                ftp.storbinary(f"STOR {filename}", fh)
        except (OSError, ftplib.Error) as e:
            raise AdapterError(tr("Upload to the printer failed: {e}", e=e)) from e
        finally:
            try:
                ftp.close()
            except Exception:  # noqa: BLE001
                pass
