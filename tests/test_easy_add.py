"""Tests for the "easy add printer" flow: PrusaLink parsing, identify-by-IP, OctoPrint one-click keys."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import discovery
from app.adapters.bambu import model_from_serial
from app.adapters.octoprint import OctoPrintAuthorizer
from app.adapters.prusalink import parse_status
from app.main import create_app
from app.models import AdapterError, Status


def fake_server(routes: dict):
    """routes: path -> (status, headers, body). Returns (server, port)."""

    class H(BaseHTTPRequestHandler):
        def _reply(self):
            path = self.path.split("?")[0]
            if path not in routes:
                self.send_response(404)
                self.end_headers()
                return
            status, headers, body = routes[path]
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _reply

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


@pytest.fixture()
def no_bambu(monkeypatch):
    monkeypatch.setattr(discovery, "BAMBU_PORT", 1)  # nothing listens there


def test_prusalink_parse_printing():
    st = parse_status(
        {"printer": {"state": "PRINTING", "temp_nozzle": 215.2, "target_nozzle": 215, "temp_bed": 60, "target_bed": 60},
         "job": {"id": 7, "progress": 42, "time_remaining": 600}},
        {"file": {"display_name": "benchy.bgcode"}},
    )
    assert st.status == Status.PRINTING
    assert st.progress == 42 and st.remaining_s == 600
    assert st.job_name == "benchy"
    assert st.extra == {"job_id": 7}


def test_prusalink_parse_attention_and_idle():
    st = parse_status({"printer": {"state": "ATTENTION"}, "job": {"id": 3}})
    assert st.status == Status.PAUSED and "waiting" in st.error
    idle = parse_status({"printer": {"state": "IDLE"}})
    assert idle.status == Status.IDLE and idle.remaining_s is None and idle.extra == {}


def test_cert_common_name():
    oid = b"\x06\x03\x55\x04\x03"
    der = b"\x30\x00" + oid + b"\x0c\x07BBL CA1" + b"junk" + oid + b"\x0c\x0f01P00A123456789"
    assert discovery.cert_common_name(der) == "01P00A123456789"
    assert discovery.cert_common_name(b"nothing here") is None


def test_model_from_serial():
    assert model_from_serial("01P00A123456789") == "P1S"
    assert model_from_serial("039XYZ") == "A1"
    assert model_from_serial("ZZZ") == ""


def test_identify_prusalink(monkeypatch, no_bambu):
    srv, port = fake_server({
        "/": (200, {"Content-Type": "text/html"}, "<html>login</html>"),
        "/api/version": (401, {"WWW-Authenticate": 'Digest realm="Printer API", nonce="x"'}, ""),
    })
    monkeypatch.setattr(discovery, "WEB_PORT", port)
    monkeypatch.setattr(discovery, "MOONRAKER_PORT", 1)
    try:
        found = asyncio.run(discovery.identify("127.0.0.1"))
    finally:
        srv.shutdown()
    assert found["kind"] == "prusalink"


def test_identify_octoprint(monkeypatch, no_bambu):
    srv, port = fake_server({"/": (200, {}, "<title>OctoPrint Login</title>")})
    monkeypatch.setattr(discovery, "WEB_PORT", port)
    monkeypatch.setattr(discovery, "MOONRAKER_PORT", 1)
    try:
        found = asyncio.run(discovery.identify("http://127.0.0.1/"))
    finally:
        srv.shutdown()
    assert found["kind"] == "octoprint" and found["host"] == "127.0.0.1"


def test_identify_klipper_with_name(monkeypatch, no_bambu):
    srv, port = fake_server({
        "/server/info": (200, {}, {"result": {"klippy_state": "ready"}}),
        "/printer/info": (200, {}, {"result": {"hostname": "voron"}}),
    })
    monkeypatch.setattr(discovery, "MOONRAKER_PORT", port)
    monkeypatch.setattr(discovery, "WEB_PORT", 1)
    try:
        found = asyncio.run(discovery.identify("127.0.0.1"))
    finally:
        srv.shutdown()
    assert found["kind"] == "moonraker" and found["name"] == "voron"


def test_identify_nothing(monkeypatch, no_bambu):
    monkeypatch.setattr(discovery, "MOONRAKER_PORT", 1)
    monkeypatch.setattr(discovery, "WEB_PORT", 1)
    assert asyncio.run(discovery.identify("127.0.0.1")) is None
    assert asyncio.run(discovery.identify("  ")) is None


def test_octoprint_authorizer_granted(monkeypatch):
    srv, port = fake_server({
        "/plugin/appkeys/probe": (204, {}, ""),
        "/plugin/appkeys/request": (201, {"Location": "/plugin/appkeys/request/tok"}, {"app_token": "tok"}),
        "/plugin/appkeys/request/tok": (200, {}, {"api_key": "SECRET"}),
    })
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    async def go():
        auth = OctoPrintAuthorizer()
        started = await auth.start(f"127.0.0.1:{port}")
        await auth.sessions[started["id"]]["task"]
        return auth.status(started["id"])

    try:
        st = asyncio.run(go())
    finally:
        srv.shutdown()
    assert st["status"] == "granted" and st["api_key"] == "SECRET"


def test_octoprint_authorizer_unsupported():
    srv, port = fake_server({})  # probe -> 404

    async def go():
        await OctoPrintAuthorizer().start(f"127.0.0.1:{port}")

    try:
        with pytest.raises(AdapterError):
            asyncio.run(go())
    finally:
        srv.shutdown()


_real_sleep = asyncio.sleep


async def _fast_sleep(s, *a, **k):
    await _real_sleep(0)


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def test_identify_endpoint_not_found(client, monkeypatch):
    async def none(host):
        return None
    monkeypatch.setattr(discovery, "identify", none)
    r = client.post("/api/printers/identify", json={"host": "10.0.0.9"})
    assert r.status_code == 404 and "detail" in r.json()


def test_identify_endpoint_found(client, monkeypatch):
    async def found(host):
        return {"kind": "moonraker", "host": host, "name": "voron", "model": "Klipper"}
    monkeypatch.setattr(discovery, "identify", found)
    r = client.post("/api/printers/identify", json={"host": "10.0.0.9"})
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "moonraker" and body["needs"] == [] and body["known"] is False


def test_discovered_hides_known_printers(client, monkeypatch):
    client.post("/api/printers", json={"name": "Kendt", "kind": "simulator", "config": {"host": "10.0.0.5"}})

    cache = client.app.state.discovery
    cache.items = {
        "a": {"kind": "moonraker", "host": "10.0.0.5", "name": "", "model": "Klipper"},
        "b": {"kind": "bambu", "host": "10.0.0.6", "serial": "01P1", "name": "", "model": "P1S"},
    }
    r = client.get("/api/discovered")
    assert r.status_code == 200
    hosts = [x["host"] for x in r.json()]
    assert hosts == ["10.0.0.6"]
    assert r.json()[0]["needs"] == ["access_code"]


def test_test_connection_returns_info(client):
    r = client.post("/api/printers/test", json={"kind": "simulator", "host": "", "name": "x"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and "info" in body
