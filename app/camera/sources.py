"""Camera sources: each one yields still frames (JPEG, or PNG for the demo camera).

A source is an object with ``mime`` and an async generator ``frames()``. Sources
are opened by :class:`~app.camera.hub.CameraHub` only while somebody is watching,
so one printer camera has at most one upstream connection however many browsers
show it.
"""
from __future__ import annotations

import asyncio
import math
import shutil
import ssl
import struct
import time
import zlib
from typing import AsyncIterator, Callable

import httpx

from ..i18n import tr

MAX_FRAME = 8 * 1024 * 1024
JPEG_SOI, JPEG_EOI = b"\xff\xd8", b"\xff\xd9"


class Msg(str):
    """A text for the user, in English, translated when it is sent.

    Camera problems happen in background tasks and are cached, while every browser can
    use its own language: keep the English and translate per request with ``local()``.
    """

    def __new__(cls, text: str, **vars):
        s = super().__new__(cls, text.format(**vars) if vars else text)
        s.text, s.vars = text, vars
        return s

    def local(self) -> str:
        return tr(self.text, **self.vars)


def local(x) -> str:
    """Translate a Msg (or the message of a CameraError) for the current request."""
    if isinstance(x, CameraError):
        x = x.args[0] if x.args else ""
    return x.local() if isinstance(x, Msg) else str(x or "")


class CameraError(Exception):
    """A camera problem shown to the user; its message is a Msg."""


# ---------------------------------------------------------------------------- MJPEG over HTTP
def boundary_of(content_type: str) -> bytes | None:
    for part in content_type.split(";"):
        k, _, v = part.strip().partition("=")
        if k.lower() == "boundary" and v:
            v = v.strip().strip('"')
            return (v if v.startswith("--") else "--" + v).encode()
    return None


class MultipartParser:
    """Splits a multipart/x-mixed-replace byte stream into frames.

    Uses Content-Length when the part has one, otherwise reads until the next
    boundary. Tolerates the missing CRLFs and odd boundaries real webcams send.
    """

    def __init__(self, boundary: bytes):
        self.boundary = boundary
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self.buf += data
        out = []
        while True:
            start = self.buf.find(self.boundary)
            if start < 0:
                if len(self.buf) > MAX_FRAME:
                    del self.buf[:-len(self.boundary)]
                return out
            head_end = self.buf.find(b"\r\n\r\n", start)
            sep = 4
            if head_end < 0:
                head_end = self.buf.find(b"\n\n", start)
                sep = 2
            if head_end < 0:
                return out
            headers = bytes(self.buf[start + len(self.boundary):head_end]).decode("latin-1", "replace")
            length = None
            for line in headers.splitlines():
                k, _, v = line.partition(":")
                if k.strip().lower() == "content-length":
                    try:
                        length = int(v.strip())
                    except ValueError:
                        pass
            body_start = head_end + sep
            if length is not None:
                if len(self.buf) < body_start + length:
                    return out
                frame = bytes(self.buf[body_start:body_start + length])
                del self.buf[:body_start + length]
            else:
                nxt = self.buf.find(self.boundary, body_start)
                if nxt < 0:
                    return out
                frame = bytes(self.buf[body_start:nxt]).rstrip(b"\r\n")
                del self.buf[:nxt]
            if frame:
                out.append(frame)


class JpegScanner:
    """Finds JPEG images in a raw byte stream (ffmpeg's mjpeg output, streams without a boundary)."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self.buf += data
        out = []
        while True:
            s = self.buf.find(JPEG_SOI)
            if s < 0:
                self.buf.clear()
                return out
            e = self.buf.find(JPEG_EOI, s + 2)
            if e < 0:
                if s:
                    del self.buf[:s]
                if len(self.buf) > MAX_FRAME:
                    self.buf.clear()
                return out
            out.append(bytes(self.buf[s:e + 2]))
            del self.buf[:e + 2]


def http_client(**kw) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=20.0), follow_redirects=True, trust_env=False,
                             verify=False, **kw)


def http_error(e: Exception) -> CameraError:
    if isinstance(e, CameraError):
        return e
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if code in (401, 403):
            return CameraError(Msg("The camera needs a login. Put the user name and password in the address (http://user:password@…)."))
        if code == 404:
            return CameraError(Msg("The camera was not found at that address (404)."))
        return CameraError(Msg("The camera answered with error {code}.", code=code))
    if isinstance(e, httpx.TimeoutException):
        return CameraError(Msg("The camera does not answer (timeout)."))
    if isinstance(e, httpx.HTTPError):
        return CameraError(Msg("Cannot connect to the camera. Check the address and that the camera is on."))
    return CameraError(Msg("Camera error: {e}", e=e))


class HttpSource:
    """An http(s) URL: an MJPEG stream, or a still image that is fetched again and again."""

    mime = "image/jpeg"

    def __init__(self, url: str, headers: dict | None = None, snapshot_interval: float = 1.0):
        self.url = url
        self.headers = headers or {}
        self.snapshot_interval = snapshot_interval

    async def frames(self) -> AsyncIterator[bytes]:
        try:
            async with http_client(headers=self.headers) as c:
                async with c.stream("GET", self.url) as r:
                    r.raise_for_status()
                    ctype = r.headers.get("content-type", "")
                    if ctype.lower().startswith("multipart/"):
                        parser = MultipartParser(boundary_of(ctype) or b"--")
                        async for chunk in r.aiter_bytes():
                            for f in parser.feed(chunk):
                                yield f
                        raise CameraError(Msg("The camera stopped the stream."))
                    if not ctype.lower().startswith("image/") and not ctype.startswith("application/octet"):
                        raise CameraError(Msg("The address is not a camera picture. Use the address of the stream itself or of a still image."))
                    self.mime = ctype.split(";")[0].strip() or "image/jpeg"
                    yield await r.aread()
                # a still image: keep fetching it
                while True:
                    await asyncio.sleep(self.snapshot_interval)
                    r = await c.get(self.url)
                    r.raise_for_status()
                    yield r.content
        except (httpx.HTTPError, CameraError) as e:
            raise http_error(e) from e


# ---------------------------------------------------------------------------- Bambu Lab P1 / A1
def bambu_auth_packet(access_code: str, user: str = "bblp") -> bytes:
    """The 80-byte login packet of the Bambu camera service on port 6000."""
    return (struct.pack("<IIII", 0x40, 0x3000, 0, 0) + user.encode("ascii").ljust(32, b"\0")
            + access_code.encode("ascii").ljust(32, b"\0"))


class BambuJpegSource:
    """Bambu P1/A1 series: still JPEGs over TLS on port 6000 (about 1-2 per second)."""

    mime = "image/jpeg"

    def __init__(self, host: str, access_code: str, port: int = 6000, tls: bool = True):
        self.host, self.code, self.port, self.tls = host, access_code, port, tls

    async def frames(self) -> AsyncIterator[bytes]:
        ctx = None
        if self.tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port, ssl=ctx), 8)
        except (OSError, asyncio.TimeoutError) as e:
            raise CameraError(Msg("Cannot connect to the printer's camera. Is the printer on and on the network?")) from e
        try:
            writer.write(bambu_auth_packet(self.code))
            await writer.drain()
            while True:
                try:
                    header = await asyncio.wait_for(reader.readexactly(16), 15)
                except asyncio.IncompleteReadError as e:
                    raise CameraError(Msg("The printer refused the camera. Check the Access Code.")) from e
                except asyncio.TimeoutError as e:
                    raise CameraError(Msg("The printer's camera sends no pictures.")) from e
                size = int.from_bytes(header[0:3], "little")
                if not 0 < size < MAX_FRAME:
                    raise CameraError(Msg("Unexpected data from the printer's camera."))
                img = await asyncio.wait_for(reader.readexactly(size), 15)
                if img[:2] == JPEG_SOI:
                    yield img
        except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError) as e:
            raise CameraError(Msg("The connection to the printer's camera was lost.")) from e
        finally:
            writer.close()


# ---------------------------------------------------------------------------- RTSP via ffmpeg
def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffmpeg_args(url: str, fps: int = 8, width: int = 1280) -> list[str]:
    rtsp = ["-rtsp_transport", "tcp"] if url.lower().startswith("rtsp") else []
    return ["-hide_banner", "-loglevel", "error", *rtsp, "-i", url, "-an",
            "-vf", f"fps={fps},scale='min({width},iw)':-2", "-q:v", "6", "-f", "mjpeg", "pipe:1"]


class FfmpegSource:
    """RTSP(S) cameras (Bambu X1/H2/P2S, IP cameras) decoded to JPEG frames by ffmpeg."""

    mime = "image/jpeg"

    def __init__(self, url: str, fps: int = 8):
        self.url, self.fps = url, fps

    async def frames(self) -> AsyncIterator[bytes]:
        exe = ffmpeg_path()
        if not exe:
            raise CameraError(Msg("This camera needs the program ffmpeg. Install it (e.g. sudo apt install ffmpeg) and try again."))
        proc = await asyncio.create_subprocess_exec(exe, *ffmpeg_args(self.url, self.fps),
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        scanner = JpegScanner()
        got = False
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(proc.stdout.read(65536), 20)
                except asyncio.TimeoutError as e:
                    raise CameraError(Msg("The camera sends no pictures.")) from e
                if not chunk:
                    break
                for f in scanner.feed(chunk):
                    got = True
                    yield f
            err = (await proc.stderr.read()).decode("utf-8", "replace").strip().splitlines()
            msg = err[-1] if err else ""
            if "401" in msg or "Unauthorized" in msg:
                raise CameraError(Msg("The camera refused the login. Check the Access Code or password."))
            if not got:
                raise CameraError(Msg("Cannot open the camera stream. ({detail})", detail=msg[:120]) if msg else Msg("Cannot open the camera stream."))
            raise CameraError(Msg("The camera stream stopped."))
        finally:
            if proc.returncode is None:
                proc.kill()
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    pass


# ---------------------------------------------------------------------------- demo camera
def png(width: int, height: int, rows: list[bytes]) -> bytes:
    """Encode RGB rows as a PNG (no dependencies)."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 3)) + chunk(b"IEND", b""))


def demo_frame(progress: float | None, t: float, active: bool, w: int = 384, h: int = 216) -> bytes:
    """A drawn view into a printer: frame, build plate, the part growing with progress, a moving print head."""
    prog = max(0.0, min(1.0, (progress or 0) / 100))
    bed_y = int(h * 0.78)
    part_w = int(w * 0.26)
    part_x = (w - part_w) // 2
    part_h = int((bed_y - 58) * prog)
    top = bed_y - part_h
    head_w, head_h = 26, 22
    sway = 0.5 + 0.5 * math.sin(t * 2.3) if active else 0.5
    head_x = int(part_x - 6 + (part_w + 12 - head_w) * sway)
    head_y = top - head_h - 2
    light = 1.0 + (0.04 * math.sin(t * 7) if active else 0)

    def shade(c, k):
        return tuple(max(0, min(255, int(v * k))) for v in c)

    rows = []
    for y in range(h):
        k = y / h
        base = (int((40 - 18 * k) * light), int((38 - 18 * k) * light), int((56 - 24 * k) * light))
        row = bytearray(bytes(base) * w)

        def fill(x0, x1, c):
            x0, x1 = max(0, x0), min(w, x1)
            if x1 > x0:
                row[x0 * 3:x1 * 3] = bytes(c) * (x1 - x0)

        fill(0, 14, shade((52, 52, 66), 1 - k * 0.3))           # frame posts
        fill(w - 14, w, shade((52, 52, 66), 1 - k * 0.3))
        if 18 <= y < 26:                                         # x gantry at the head's height
            pass
        if head_y + 6 <= y < head_y + 12:
            fill(14, w - 14, (70, 70, 88) if y < head_y + 9 else (54, 54, 70))
        if head_y <= y < head_y + head_h:                        # print head
            yy = y - head_y
            fill(head_x, head_x + head_w, (232, 232, 238) if yy < 4 else (205, 206, 214) if yy < head_h - 5 else (60, 60, 70))
            if 6 <= yy < 12:
                fill(head_x + 4, head_x + 9, (120, 200, 255) if active else (130, 130, 140))
        if head_y + head_h <= y < top and active:                 # nozzle
            fill(head_x + head_w // 2 - 2, head_x + head_w // 2 + 2, (255, 150, 70))
        if top <= y < bed_y and part_h:                          # the part, with visible layer lines
            layer = (y - top) % 4 < 2
            c = (126, 110, 252) if layer else (112, 96, 236)
            fill(part_x, part_x + part_w, c)
            fill(part_x, part_x + 3, shade(c, .8))
            fill(part_x + part_w - 3, part_x + part_w, shade(c, .7))
            if active and y == top:
                fill(head_x + head_w // 2 - 8, head_x + head_w // 2 + 8, (170, 160, 255))
        if bed_y <= y < bed_y + 4:                               # build plate
            fill(int(w * 0.07), int(w * 0.93), (156, 160, 150) if y == bed_y else (110, 112, 104))
        elif bed_y + 4 <= y < bed_y + 12:
            fill(int(w * 0.07), int(w * 0.93), (44, 46, 52))
        elif bed_y + 12 <= y < bed_y + 15 and active:            # glow from the heated bed
            fill(int(w * 0.1), int(w * 0.9), (70, 36, 34))
        rows.append(bytes(row))
    return png(w, h, rows)


class DemoSource:
    mime = "image/png"

    def __init__(self, state: Callable[[], tuple[float | None, bool]], interval: float = 0.5):
        self.state, self.interval = state, interval

    async def frames(self) -> AsyncIterator[bytes]:
        while True:
            progress, active = self.state()
            yield await asyncio.to_thread(demo_frame, progress, time.monotonic(), active)
            await asyncio.sleep(self.interval)
