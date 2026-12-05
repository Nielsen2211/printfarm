"""Finds each printer's camera and keeps one CameraHub per printer.

Per-printer settings (settings key ``camera.printers``, keyed by printer id):
    mode: "auto" (the printer's own camera) | "url" (an address you type) | "off"
    url: http(s) MJPEG/still image or rtsp(s) address, used when mode is "url"
    rotate: 0/90/180/270, flip_h, flip_v: how the picture is turned (done in the browser)
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

from ..adapters.base import PrinterAdapter
from ..i18n import add_translations
from ..manager import MASK, PrinterManager
from ..prefs import Prefs
from .hub import CameraHub
from .sources import BambuJpegSource, DemoSource, FfmpegSource, HttpSource, Msg, ffmpeg_path, local

log = logging.getLogger(__name__)

DEFAULTS = {"dashboard": True, "printers": {}}
PRINTER_DEFAULTS = {"mode": "auto", "url": "", "rotate": 0, "flip_h": False, "flip_v": False}
RTSP_MODELS = re.compile(r"(x1|h2|p2)", re.I)  # Bambu models with an RTSP camera
JPEG_MODELS = re.compile(r"(p1|a1)", re.I)  # Bambu models with the JPEG camera on port 6000
RETRY_MISSING_S = 30  # look again this soon when no camera was found


@dataclass
class Camera:
    """What we know about one printer's camera. ``source`` is None when there is none to show."""
    available: bool
    kind: str = ""          # bambu-jpeg | rtsp | mjpeg | snapshot | demo
    label: str = ""         # shown to the user, e.g. Msg("Bambu camera")
    reason: str = ""        # English Msg, translated when sent: why there is no picture and what to do
    rotate: int = 0
    flip_h: bool = False
    flip_v: bool = False
    source: object = field(default=None, repr=False)
    detected_at: float = field(default_factory=time.time)
    key: str = ""           # what it was found from; a change (new IP, access code, ...) means look again

    def public(self, pid: int, settings: dict) -> dict:
        return {"printer_id": pid, "available": self.available, "kind": self.kind, "label": local(self.label),
                "reason": local(self.reason), "rotate": self.rotate, "flip_h": self.flip_h, "flip_v": self.flip_v,
                "settings": {**settings, "url": mask_url(settings.get("url", ""))}}


add_translations("da", {
    "This printer shows its camera on its own page (WebRTC), which cannot be shown here. "
    "<a href=\"{url}\" target=\"_blank\" rel=\"noopener\">Open the camera</a>":
        "Denne printer viser sit kamera på sin egen side (WebRTC), som ikke kan vises her. "
        "<a href=\"{url}\" target=\"_blank\" rel=\"noopener\">Åbn kameraet</a>",
    "This camera sends video that needs the program ffmpeg on this computer. Install it (e.g. sudo apt install ffmpeg) and try again.":
        "Dette kamera sender video, som kræver programmet ffmpeg på computeren. Installer det (fx sudo apt install ffmpeg) og prøv igen.",
    "{brand} camera": "{brand}-kamera",
})


async def adapter_camera(adapter) -> Camera:
    """A camera the printer's adapter knows about itself (Elegoo, Creality, Anycubic): see PrinterAdapter.camera()."""
    try:
        info = await adapter.camera()
    except Exception:  # noqa: BLE001 - a camera question must never break the page
        log.exception("camera lookup failed")
        info = None
    if not info or not info.get("url"):
        return Camera(False, reason=Msg("The printer is not connected yet. Try again in a moment."))
    label = Msg("{brand} camera", brand=info.get("label") or "Printer")
    fmt = info.get("format", "mjpeg")
    if fmt == "webpage":
        return Camera(False, "webpage", label, Msg(
            "This printer shows its camera on its own page (WebRTC), which cannot be shown here. "
            "<a href=\"{url}\" target=\"_blank\" rel=\"noopener\">Open the camera</a>", url=info["url"]))
    if fmt == "ffmpeg":
        if not ffmpeg_path():
            return Camera(False, "rtsp", label, Msg("This camera sends video that needs the program ffmpeg on this computer. "
                                                    "Install it (e.g. sudo apt install ffmpeg) and try again."))
        return Camera(True, "rtsp", label, source=FfmpegSource(info["url"]))
    return Camera(True, "mjpeg", label, source=HttpSource(info["url"]))


def mask_url(url: str) -> str:
    """Hide the password in user:password@host."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if parts.password:
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
        return urlunsplit(parts._replace(netloc=f"{parts.username}:{MASK}@{host}"))
    return url


def unmask_url(new: str, old: str) -> str:
    """Put the stored password back when the form sends the masked address unchanged."""
    if MASK not in new:
        return new
    try:
        old_pw = urlsplit(old).password or ""
    except ValueError:
        old_pw = ""
    return new.replace(MASK, old_pw, 1)


def source_for_url(url: str, headers: dict | None = None):
    url = url.strip()
    scheme = urlsplit(url).scheme.lower()
    if scheme in ("rtsp", "rtsps"):
        return FfmpegSource(url), "rtsp"
    if scheme in ("http", "https"):
        snap = "snapshot" in url.lower() or url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png"))
        return HttpSource(url, headers), "snapshot" if snap else "mjpeg"
    raise ValueError(Msg("The address must start with http://, https://, rtsp:// or rtsps://"))


def web_root(host: str) -> str:
    """http://host (port 80) from a Moonraker address like voron.local:7125: webcams live behind the web UI."""
    host = (host or "").strip().rstrip("/")
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    p = urlsplit(host)
    netloc = p.hostname or ""
    if p.port and p.port != 7125:
        netloc += f":{p.port}"
    return f"{p.scheme}://{netloc}"


def moonraker_webcam(webcams: list[dict]) -> dict | None:
    cams = [w for w in webcams if w.get("enabled", True)]
    return cams[0] if cams else None


def octoprint_webcam(settings: dict) -> dict | None:
    """Webcam settings from OctoPrint's /api/settings (classic webcam plugin or the old webcam section)."""
    cw = ((settings.get("plugins") or {}).get("classicwebcam") or {})
    wc = settings.get("webcam") or {}
    stream = cw.get("stream") or wc.get("streamUrl")
    snap = cw.get("snapshot") or wc.get("snapshotUrl")
    if wc.get("webcamEnabled") is False or not (stream or snap):
        return None
    return {"stream": stream, "snapshot": snap, "flip_h": bool(cw.get("flipH", wc.get("flipH"))),
            "flip_v": bool(cw.get("flipV", wc.get("flipV"))), "rotate90": bool(cw.get("rotate90", wc.get("rotate90")))}


def bambu_camera(cfg: dict, model: str, state_extra: dict, connected: bool = True) -> Camera:
    """X1/H2/P2S stream RTSP on port 322 (needs ffmpeg); P1/A1 send JPEGs on port 6000.

    The printer tells which in ``ipcam.rtsp_url``: an rtsps:// address, "disable" when
    LAN liveview is off, or nothing on models without RTSP.
    """
    host, code = (cfg.get("host") or "").strip(), (cfg.get("access_code") or "").strip()
    if not (host and code):
        return Camera(False, reason=Msg("The printer has no IP address or Access Code."))
    rtsp = str(state_extra.get("rtsp_url") or "")
    jpeg_model = bool(JPEG_MODELS.search(model or ""))
    rtsp_model = bool(RTSP_MODELS.search(model or ""))
    if rtsp.startswith("rtsp") and not jpeg_model:
        if not ffmpeg_path():
            return Camera(False, "rtsp", Msg("Bambu camera"),
                          Msg("This printer sends video that needs the program ffmpeg on this computer. "
                             "Install it (e.g. sudo apt install ffmpeg) and try again."))
        return Camera(True, "rtsp", Msg("Bambu camera"), source=FfmpegSource(f"rtsps://bblp:{code}@{host}:322/streaming/live/1"))
    if jpeg_model or (not rtsp and not rtsp_model):
        return Camera(True, "bambu-jpeg", Msg("Bambu camera"), source=BambuJpegSource(host, code))
    if not rtsp and not connected:
        return Camera(False, reason=Msg("The printer is not connected yet. Try again in a moment."))
    return Camera(False, "rtsp", Msg("Bambu camera"),
                  Msg("Turn on <b>LAN Mode Liveview</b> on the printer's screen (Settings → Network), then the camera can be seen here."))


class CameraService:
    def __init__(self, db, manager: PrinterManager):
        self.db, self.manager = db, manager
        self.prefs = Prefs(db, "camera", DEFAULTS)
        self.hubs: dict[int, CameraHub] = {}
        self.cams: dict[int, Camera] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        manager.events.subscribe(self._on_event)

    # ---- settings -----------------------------------------------------
    def printer_settings(self, pid: int) -> dict:
        return {**PRINTER_DEFAULTS, **(self.prefs.get("printers") or {}).get(str(pid), {})}

    def set_printer_settings(self, pid: int, values: dict) -> dict:
        allp = dict(self.prefs.get("printers") or {})
        old = self.printer_settings(pid)
        new = {**old, **{k: v for k, v in values.items() if k in PRINTER_DEFAULTS}}
        new["url"] = unmask_url(new.get("url", ""), old.get("url", ""))
        allp[str(pid)] = new
        self.prefs.update({"printers": allp})
        self.forget(pid)
        return new

    def _on_event(self, event: str, pid: int, data: dict):
        if event == "printer_removed":
            allp = dict(self.prefs.get("printers") or {})
            if allp.pop(str(pid), None) is not None:
                self.prefs.update({"printers": allp})
            self.forget(pid)
        elif event == "printer_added":
            self.forget(pid)

    def forget(self, pid: int):
        """Drop what we found out about a printer's camera (after its settings changed)."""
        self.cams.pop(pid, None)
        hub = self.hubs.pop(pid, None)
        if hub:
            asyncio.ensure_future(hub.close())

    async def close(self):
        for pid in list(self.hubs):
            hub = self.hubs.pop(pid)
            await hub.close()

    # ---- finding the camera ---------------------------------------------
    async def camera(self, pid: int, refresh: bool = False) -> Camera | None:
        rt = self.manager.printers.get(pid)
        row = rt.row if rt else self.db.get_printer(pid)
        if not row:
            return None
        extra = rt.state.extra if rt else {}
        key = json.dumps([row["kind"], row["config"], row.get("model"), row.get("enabled"), self.printer_settings(pid),
                          (extra or {}).get("rtsp_url")], sort_keys=True, default=str)

        def fresh(c):
            return c and not refresh and c.key == key and (c.available or time.time() - c.detected_at < RETRY_MISSING_S)

        if fresh(self.cams.get(pid)):
            return self.cams[pid]
        lock = self._locks.setdefault(pid, asyncio.Lock())
        async with lock:
            if fresh(self.cams.get(pid)):
                return self.cams[pid]
            s = self.printer_settings(pid)
            try:
                cam = await self._detect(pid, row, s)
            except Exception as e:  # noqa: BLE001
                log.exception("camera detection failed for %s", pid)
                cam = Camera(False, reason=Msg("Could not find the camera: {e}", e=e))
            # the user's own picture settings win over what the printer reports
            if s["rotate"] or s["flip_h"] or s["flip_v"] or s["mode"] == "url":
                cam.rotate, cam.flip_h, cam.flip_v = int(s["rotate"]) % 360, bool(s["flip_h"]), bool(s["flip_v"])
            cam.key = key
            old = self.cams.get(pid)
            self.cams[pid] = cam
            if old is None or refresh or old.source is not cam.source:
                hub = self.hubs.pop(pid, None)
                if hub:
                    await hub.close()
            return cam

    async def _detect(self, pid: int, row: dict, s: dict) -> Camera:
        if s["mode"] == "off":
            return Camera(False, reason=Msg("The camera is turned off for this printer."))
        if s["mode"] == "url":
            if not s["url"].strip():
                return Camera(False, reason=Msg("Type the camera's address under Camera settings."))
            src, kind = source_for_url(s["url"])
            return Camera(True, kind, Msg("Camera"), source=src)
        if not row["enabled"]:
            return Camera(False, reason=Msg("The printer is turned off."))
        kind, cfg = row["kind"], row["config"]
        rt = self.manager.printers.get(pid)
        if kind == "simulator":
            if cfg.get("camera") is False:
                return Camera(False, reason=Msg("The demo printer has no camera."))
            def state():
                rt = self.manager.printers.get(pid)
                if not rt:
                    return 0, False
                st, status = rt.state, rt.state.status.value
                if status in ("finished", "failed"):  # the part stays on the plate until it is cleared
                    left = bool(rt.row.get("plate_clear_pending"))
                    return (100 if status == "finished" else st.progress or 30) if left else 0, False
                return (st.progress or 0) if status != "idle" else 0, status in ("printing", "preparing")
            return Camera(True, "demo", Msg("Demo camera"), source=DemoSource(state))
        if kind == "bambu":
            st = rt.state if rt else None
            connected = bool(st and st.status.value != "offline")
            return bambu_camera(cfg, row.get("model", ""), (st.extra if st else {}) or {}, connected)
        if kind == "moonraker" and rt:
            r = await rt.adapter.request("GET", "/server/webcams/list")
            cam = moonraker_webcam((r.json().get("result") or {}).get("webcams") or [])
            if not cam:
                return Camera(False, reason=Msg("Klipper has no webcam set up. Add one in Mainsail/Fluidd under Settings → Webcams, or type the camera's address here."))
            root = web_root(cfg.get("host", ""))
            service = (cam.get("service") or "mjpegstreamer").lower()
            stream = cam.get("stream_url") or ""
            snap = cam.get("snapshot_url") or ""
            if service in ("mjpegstreamer", "uv4l-mjpeg", "ipstream") and stream:
                src = HttpSource(urljoin(root + "/", stream))
                kind_ = "mjpeg"
            elif snap:  # webrtc/hls/adaptive cameras: their still image works everywhere
                src = HttpSource(urljoin(root + "/", snap), snapshot_interval=0.5)
                kind_ = "snapshot"
            else:
                return Camera(False, reason=Msg("This camera type is not supported. Type the address of an MJPEG stream or still image here."))
            return Camera(True, kind_, cam.get("name") or "Webcam", rotate=int(cam.get("rotation") or 0) % 360,
                          flip_h=bool(cam.get("flip_horizontal")), flip_v=bool(cam.get("flip_vertical")), source=src)
        if kind == "octoprint" and rt:
            r = await rt.adapter.request("GET", "/api/settings")
            wc = octoprint_webcam(r.json())
            if not wc:
                return Camera(False, reason=Msg("OctoPrint has no webcam turned on. Turn it on in OctoPrint, or type the camera's address here."))
            root = rt.adapter.url
            headers = rt.adapter.headers()
            if wc["stream"]:
                src, kind_ = HttpSource(urljoin(root + "/", wc["stream"])), "mjpeg"
            else:
                src, kind_ = HttpSource(urljoin(root + "/", wc["snapshot"]), snapshot_interval=0.5), "snapshot"
            src.headers = headers if urlsplit(src.url).netloc == urlsplit(root).netloc else {}
            return Camera(True, kind_, Msg("OctoPrint webcam"), rotate=270 if wc["rotate90"] else 0,
                          flip_h=wc["flip_h"], flip_v=wc["flip_v"], source=src)
        if rt and type(rt.adapter).camera is not PrinterAdapter.camera:
            return await adapter_camera(rt.adapter)
        return Camera(False, reason=Msg("The printer is not connected yet. Try again in a moment."))

    def hub(self, pid: int, cam: Camera) -> CameraHub:
        hub = self.hubs.get(pid)
        if hub is None:
            hub = self.hubs[pid] = CameraHub(lambda: cam.source)
        return hub

    def viewers(self, pid: int) -> int:
        h = self.hubs.get(pid)
        return len(h.viewers) if h else 0
