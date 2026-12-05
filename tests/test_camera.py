"""Camera feeds: stream parsing, source detection, the shared hub and the API."""
import asyncio
import http.server
import shutil
import socketserver
import struct
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.adapters.bambu import parse_report
from app.camera import hub as hub_mod
from app.camera.hub import CameraHub
from app.camera.service import (bambu_camera, mask_url, moonraker_webcam, octoprint_webcam, source_for_url,
                                unmask_url, web_root)
from app.camera.sources import (BambuJpegSource, CameraError, FfmpegSource, HttpSource, JpegScanner,
                                MultipartParser, bambu_auth_packet, boundary_of, demo_frame)
from app.main import create_app
from app.manager import MASK

JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-body" + b"\xff\xd9"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c


def add_sim(client, **cfg):
    r = client.post("/api/printers", json={"name": "Demo", "kind": "simulator", "config": {"speed": 60, **cfg}})
    assert r.status_code == 201
    return r.json()["id"]


# ---------------------------------------------------------------- parsing
def test_boundary_of():
    assert boundary_of("multipart/x-mixed-replace; boundary=frame") == b"--frame"
    assert boundary_of('multipart/x-mixed-replace;boundary="--myboundary"') == b"--myboundary"
    assert boundary_of("image/jpeg") is None


def test_multipart_parser_with_and_without_length():
    a, b = JPEG, JPEG.replace(b"fake", b"next")
    data = (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(a) + a + b"\r\n"
            b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + b + b"\r\n--frame\r\n")
    p = MultipartParser(b"--frame")
    frames = []
    for i in range(0, len(data), 7):  # arrives in small pieces
        frames += p.feed(data[i:i + 7])
    assert frames == [a, b]


def test_jpeg_scanner():
    s = JpegScanner()
    data = b"junk" + JPEG + JPEG[:5]
    assert s.feed(data) == [JPEG]
    assert s.feed(JPEG[5:] + b"x") == [JPEG]


def test_bambu_auth_packet():
    pkt = bambu_auth_packet("12345678")
    assert len(pkt) == 80
    assert struct.unpack("<IIII", pkt[:16]) == (0x40, 0x3000, 0, 0)
    assert pkt[16:20] == b"bblp" and pkt[48:56] == b"12345678"


def test_bambu_report_keeps_camera_kind():
    st = parse_report({"gcode_state": "IDLE", "ipcam": {"rtsp_url": "rtsps://10.0.0.5/streaming/live/1"}})
    assert st.extra["rtsp_url"].startswith("rtsps://")
    assert "rtsp_url" not in parse_report({"gcode_state": "IDLE"}).extra


def test_bambu_camera_choice(monkeypatch):
    cfg = {"host": "10.0.0.5", "access_code": "abcd1234"}
    monkeypatch.setattr("app.camera.service.ffmpeg_path", lambda: "/usr/bin/ffmpeg")
    cam = bambu_camera(cfg, "P1S", {})
    assert cam.available and cam.kind == "bambu-jpeg"
    cam = bambu_camera(cfg, "", {})  # unknown model, no RTSP reported: try the JPEG camera
    assert cam.available and cam.kind == "bambu-jpeg"
    cam = bambu_camera(cfg, "X1C", {"rtsp_url": "rtsps://10.0.0.5/streaming/live/1"})
    assert cam.available and cam.kind == "rtsp" and "bblp:abcd1234@10.0.0.5:322" in cam.source.url
    cam = bambu_camera(cfg, "X1C", {"rtsp_url": "disable"})
    assert not cam.available and "LAN Mode Liveview" in cam.reason
    cam = bambu_camera(cfg, "H2D", {}, connected=False)
    assert not cam.available and "not connected" in cam.reason
    monkeypatch.setattr("app.camera.service.ffmpeg_path", lambda: None)
    cam = bambu_camera(cfg, "X1C", {"rtsp_url": "rtsps://10.0.0.5/streaming/live/1"})
    assert not cam.available and "ffmpeg" in cam.reason
    assert not bambu_camera({"host": ""}, "P1S", {}).available


def test_klipper_and_octoprint_config():
    assert moonraker_webcam([{"name": "a", "enabled": False}, {"name": "b"}])["name"] == "b"
    assert moonraker_webcam([]) is None
    assert web_root("voron.local:7125") == "http://voron.local"
    assert web_root("http://10.0.0.9:8080") == "http://10.0.0.9:8080"
    wc = octoprint_webcam({"webcam": {"webcamEnabled": True, "streamUrl": "/webcam/?action=stream", "rotate90": True}})
    assert wc["stream"] == "/webcam/?action=stream" and wc["rotate90"]
    wc = octoprint_webcam({"plugins": {"classicwebcam": {"stream": "http://cam/s", "flipH": True}}, "webcam": {}})
    assert wc["stream"] == "http://cam/s" and wc["flip_h"]
    assert octoprint_webcam({"webcam": {"webcamEnabled": False, "streamUrl": "/x"}}) is None


def test_source_for_url_and_masking():
    assert source_for_url("rtsp://cam/live")[1] == "rtsp"
    assert source_for_url("http://cam/?action=stream")[1] == "mjpeg"
    assert source_for_url("http://cam/?action=snapshot")[1] == "snapshot"
    with pytest.raises(ValueError):
        source_for_url("cam.local")
    m = mask_url("rtsp://admin:secret@10.0.0.7:554/live")
    assert "secret" not in m and "admin:" in m
    assert unmask_url(m, "rtsp://admin:secret@10.0.0.7:554/live") == "rtsp://admin:secret@10.0.0.7:554/live"
    assert mask_url("http://cam/s") == "http://cam/s"


def test_demo_frame_is_png():
    img = demo_frame(40, 1.0, True)
    assert img.startswith(b"\x89PNG") and len(img) > 500


# ---------------------------------------------------------------- sources against fake cameras
class _MJPEGHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/snap"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(JPEG)))
            self.end_headers()
            self.wfile.write(JPEG)
            return
        if self.path.startswith("/secret"):
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace;boundary=boundarydonotcross")
        self.end_headers()
        try:
            for _ in range(50):
                self.wfile.write(b"--boundarydonotcross\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(JPEG) + JPEG + b"\r\n")
                self.wfile.flush()
                time.sleep(0.02)
        except OSError:
            pass


@pytest.fixture()
def mjpeg_server():
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _MJPEGHandler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


async def take(source, n):
    out = []
    gen = source.frames()
    try:
        async for f in gen:
            out.append(f)
            if len(out) >= n:
                break
    finally:
        await gen.aclose()
    return out


def test_http_source_mjpeg_snapshot_and_errors(mjpeg_server):
    assert asyncio.run(take(HttpSource(f"{mjpeg_server}/?action=stream"), 3)) == [JPEG] * 3
    assert asyncio.run(take(HttpSource(f"{mjpeg_server}/snap", snapshot_interval=0.01), 2)) == [JPEG] * 2
    with pytest.raises(CameraError, match="login"):
        asyncio.run(take(HttpSource(f"{mjpeg_server}/secret"), 1))
    with pytest.raises(CameraError, match="connect"):
        asyncio.run(take(HttpSource("http://127.0.0.1:1/"), 1))


def test_bambu_jpeg_source_against_fake_printer():
    async def run():
        got_auth = []

        async def printer(reader, writer):
            got_auth.append(await reader.readexactly(80))
            for _ in range(3):
                writer.write(struct.pack("<IIII", len(JPEG), 0, 1, 0) + JPEG)
                await writer.drain()
            await asyncio.sleep(0.2)
            writer.close()

        server = await asyncio.start_server(printer, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        frames = await take(BambuJpegSource("127.0.0.1", "12345678", port=port, tls=False), 3)
        server.close()
        return got_auth, frames

    auth, frames = asyncio.run(run())
    assert auth == [bambu_auth_packet("12345678")]
    assert frames == [JPEG] * 3


def test_bambu_jpeg_source_wrong_code():
    async def run():
        async def printer(reader, writer):
            await reader.readexactly(80)
            writer.close()  # the printer hangs up on a wrong access code

        server = await asyncio.start_server(printer, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            await take(BambuJpegSource("127.0.0.1", "wrong", port=port, tls=False), 1)
        finally:
            server.close()

    with pytest.raises(CameraError, match="Access Code"):
        asyncio.run(run())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_ffmpeg_source_decodes_video(tmp_path):
    video = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10", "-t", "2",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    frames = asyncio.run(take(FfmpegSource(str(video), fps=5), 3))
    assert len(frames) == 3 and all(f.startswith(b"\xff\xd8") and f.endswith(b"\xff\xd9") for f in frames)


# ---------------------------------------------------------------- hub
class CountingSource:
    mime = "image/jpeg"

    def __init__(self, fail=False):
        self.opened = 0
        self.fail = fail

    async def frames(self):
        self.opened += 1
        if self.fail:
            raise CameraError("Kameraet er væk")
        i = 0
        while True:
            i += 1
            yield JPEG + bytes([i % 256])
            await asyncio.sleep(0.01)


def test_hub_shares_one_connection_and_stops_when_idle(monkeypatch):
    async def run():
        src = CountingSource()
        hub = CameraHub(lambda: src, idle_grace=0.05)

        async def watch(n):
            out = []
            async for f in hub.stream():
                out.append(f)
                if len(out) >= n:
                    break
            return out

        a, b = await asyncio.gather(watch(5), watch(5))
        assert len(a) == 5 and len(b) == 5
        snap = await hub.snapshot()
        assert snap.mime == "image/jpeg"
        await asyncio.sleep(0.3)
        assert not hub.running  # nobody watching: the camera is closed again
        opened = src.opened
        await hub.close()
        return opened

    assert asyncio.run(run()) == 1


def test_hub_reports_errors(monkeypatch):
    monkeypatch.setattr(hub_mod, "RETRY_S", (0.01,))

    async def run():
        hub = CameraHub(lambda: CountingSource(fail=True), idle_grace=0.05)
        with pytest.raises(CameraError, match="væk"):
            await hub.snapshot(timeout=2)
        with pytest.raises(CameraError, match="væk"):
            async for _ in hub.stream():
                pass
        await hub.close()

    asyncio.run(run())


# ---------------------------------------------------------------- API
def test_demo_camera_snapshot_and_stream(client):
    pid = add_sim(client, initial="printing")
    cams = client.get("/api/camera").json()
    assert cams["dashboard"] is True
    cam = next(c for c in cams["cameras"] if c["printer_id"] == pid)
    assert cam["available"] and cam["kind"] == "demo"

    r = client.get(f"/api/camera/{pid}/snapshot")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content.startswith(b"\x89PNG")
    assert "no-store" in r.headers["cache-control"]

    r = client.get(f"/api/camera/{pid}/stream?frames=2")
    assert r.status_code == 200 and r.headers["content-type"].startswith("multipart/x-mixed-replace")
    frames = MultipartParser(b"--pfframe").feed(r.content + b"--pfframe")
    assert len(frames) == 2 and all(f.startswith(b"\x89PNG") for f in frames)


def test_camera_settings(client, mjpeg_server):
    pid = add_sim(client)
    r = client.put(f"/api/camera/{pid}", json={"mode": "off"})
    assert r.status_code == 200 and not r.json()["available"] and "turned off" in r.json()["reason"]
    assert client.get(f"/api/camera/{pid}/snapshot").status_code == 409

    assert client.put(f"/api/camera/{pid}", json={"rotate": 45}).status_code == 400
    r = client.put(f"/api/camera/{pid}", json={"mode": "url", "url": "cam.local"})
    assert r.status_code == 400 and "http://" in r.json()["detail"]

    url = mjpeg_server.replace("http://", "http://user:pw@") + "/?action=stream"
    r = client.put(f"/api/camera/{pid}", json={"mode": "url", "url": url, "rotate": 180, "flip_h": True})
    body = r.json()
    assert body["available"] and body["kind"] == "mjpeg" and body["rotate"] == 180 and body["flip_h"]
    assert "pw" not in body["settings"]["url"]  # the password is never sent back
    # saving the masked address keeps the stored password
    client.put(f"/api/camera/{pid}", json={"url": body["settings"]["url"]})
    assert client.app.state.camera.printer_settings(pid)["url"] == url

    r = client.get(f"/api/camera/{pid}/snapshot")
    assert r.status_code == 200 and r.content == JPEG

    assert client.post("/api/camera/test", json={"url": mjpeg_server + "/snap"}).json()["ok"]
    t = client.post("/api/camera/test", json={"url": "http://127.0.0.1:1/"}).json()
    assert not t["ok"] and t["message"]

    # a dead camera answers with a readable error instead of an empty stream
    client.put(f"/api/camera/{pid}", json={"url": "http://127.0.0.1:1/?action=stream"})
    r = client.get(f"/api/camera/{pid}/stream")
    assert r.status_code == 503 and "connect" in r.json()["detail"]

    assert client.put("/api/camera", json={"dashboard": False}).json() == {"dashboard": False}

    client.delete(f"/api/printers/{pid}")
    assert str(pid) not in (client.app.state.camera.prefs.get("printers") or {})
    assert client.get(f"/api/camera/{pid}").status_code == 404


def test_camera_module_is_ready(client):
    mods = {m["id"]: m for m in client.get("/api/modules").json()}
    assert mods["camera"]["ready"] and mods["camera"]["enabled"]


def test_camera_follows_printer_changes(client):
    """Editing the printer (new IP, access code, model) makes us look for the camera again."""
    r = client.post("/api/printers", json={"name": "B", "kind": "bambu", "model": "P1S",
                                           "config": {"host": "", "serial": "X", "access_code": "12345678"}})
    pid = r.json()["id"]
    cam = client.get(f"/api/camera/{pid}").json()
    assert not cam["available"] and "IP address" in cam["reason"]
    client.put(f"/api/printers/{pid}", json={"name": "B", "kind": "bambu", "model": "P1S", "enabled": False,
                                             "config": {"host": "127.0.0.1", "serial": "X", "access_code": MASK}})
    cam = client.get(f"/api/camera/{pid}").json()
    assert not cam["available"] and "turned off" in cam["reason"]
    client.put(f"/api/printers/{pid}", json={"name": "B", "kind": "bambu", "model": "P1S", "enabled": True,
                                             "config": {"host": "127.0.0.1", "serial": "X", "access_code": MASK}})
    cam = client.get(f"/api/camera/{pid}").json()
    assert cam["available"] and cam["kind"] == "bambu-jpeg"
    assert client.app.state.camera.cams[pid].source.code == "12345678"  # the masked code was kept


def test_camera_texts_follow_each_browsers_language(client):
    """Reasons and errors are cached per printer, but every browser gets them in its own language."""
    pid = add_sim(client)
    client.put(f"/api/camera/{pid}", json={"mode": "off"}, headers={"X-Lang": "da"})
    assert "slået fra" in client.get(f"/api/camera/{pid}", headers={"X-Lang": "da"}).json()["reason"]
    assert client.get(f"/api/camera/{pid}", headers={"X-Lang": "en"}).json()["reason"].startswith("The camera is turned off")

    client.put(f"/api/camera/{pid}", json={"mode": "url", "url": "http://127.0.0.1:1/?action=stream"})
    r = client.get(f"/api/camera/{pid}/snapshot", headers={"X-Lang": "da"})
    assert r.status_code == 503 and "forbinde" in r.json()["detail"]
    r = client.get(f"/api/camera/{pid}/snapshot", headers={"X-Lang": "en"})
    assert r.status_code == 503 and "connect" in r.json()["detail"]
    assert "connect" in client.get(f"/api/camera/{pid}", headers={"X-Lang": "en"}).json()["error"]

    r = client.put(f"/api/camera/{pid}", json={"mode": "url", "url": "cam.local"}, headers={"X-Lang": "da"})
    assert r.status_code == 400 and "Adressen skal starte" in r.json()["detail"]
    r = client.put(f"/api/camera/{pid}", json={"mode": "url", "url": "cam.local"}, headers={"X-Lang": "en"})
    assert "must start with" in r.json()["detail"]
