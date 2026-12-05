"""Elegoo, Creality and Anycubic: status parsing, handshakes, fake printers end to end."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from websockets.asyncio.server import serve

from app import discovery
from app.adapters import anycubic, creality, elegoo
from app.adapters.aes import cbc_decrypt, decrypt_block
from app.models import AdapterError, PrinterState, Status


# ----------------------------------------------------------------------------- helpers
def run(coro):
    return asyncio.run(coro)


class Recorder:
    def __init__(self):
        self.states: list[PrinterState] = []

    def __call__(self, st):
        self.states.append(st)

    @property
    def last(self):
        return self.states[-1] if self.states else None


async def until(pred, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


class Uploads(BaseHTTPRequestHandler):
    """Records POST/PUT bodies; answers with self.server.reply (JSON)."""

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.server.got.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                                "body": self.rfile.read(n)})
        data = json.dumps(self.server.reply(self.path)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_PUT = do_GET = _body

    def log_message(self, *a):
        pass


def http_server(reply=lambda path: {}):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Uploads)
    srv.got, srv.reply = [], reply
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


# ----------------------------------------------------------------------------- AES
def test_aes_fips197_vector():
    key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    assert decrypt_block(bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a"), key).hex() == "00112233445566778899aabbccddeeff"
    key256 = bytes(range(32))
    assert decrypt_block(bytes.fromhex("8ea2b7ca516745bfeafc49904b496089"), key256).hex() == "00112233445566778899aabbccddeeff"


def test_aes_bad_padding_is_refused():
    with pytest.raises(ValueError):
        cbc_decrypt(bytes(16), b"k" * 16, b"i" * 16)


# ----------------------------------------------------------------------------- Elegoo SDCP
def sdcp(machine, job, **pi):
    return {"CurrentStatus": [machine], "TempOfNozzle": 210.5, "TempTargetNozzle": 220, "TempOfHotbed": 59.8,
            "TempTargetHotbed": 60, "TempOfBox": 31,
            "PrintInfo": {"Status": job, "CurrentLayer": 50, "TotalLayer": 200, "CurrentTicks": 1200, "TotalTicks": 4800,
                          "Filename": "benchy.gcode", "Progress": 25, "ErrorNumber": 0, **pi}}


def test_sdcp_printing():
    st = elegoo.parse_sdcp_status(sdcp(1, 13))
    assert st.status == Status.PRINTING
    assert st.progress == 25 and st.layer == 50 and st.total_layers == 200
    assert st.remaining_s == 3600  # FDM ticks are seconds
    assert st.job_name == "benchy"
    assert st.nozzle_temp == 210.5 and st.bed_target == 60 and st.chamber_temp == 31


def test_sdcp_states():
    assert elegoo.parse_sdcp_status(sdcp(1, 16)).status == Status.PREPARING   # preheating
    assert elegoo.parse_sdcp_status(sdcp(1, 6)).status == Status.PAUSED
    assert elegoo.parse_sdcp_status(sdcp(1, 5)).status == Status.PAUSED      # pausing
    assert elegoo.parse_sdcp_status(sdcp(0, 9)).status == Status.FINISHED
    assert elegoo.parse_sdcp_status(sdcp(0, 9)).progress == 100
    assert elegoo.parse_sdcp_status(sdcp(0, 8)).status == Status.FAILED
    idle = elegoo.parse_sdcp_status(sdcp(0, 0))
    assert idle.status == Status.IDLE and idle.job_name is None and idle.progress is None
    assert elegoo.parse_sdcp_status(sdcp(9, 0)).status == Status.IDLE        # homing by hand is no print
    # "file transferring" next to printing counts as printing
    assert elegoo.parse_sdcp_status({**sdcp(1, 13), "CurrentStatus": [2, 1]}).status == Status.PRINTING


def test_sdcp_resin_ticks_are_milliseconds_and_errors_are_explained():
    st = elegoo.parse_sdcp_status({"CurrentStatus": [1], "PrintInfo": {"Status": 3, "CurrentTicks": 1000, "TotalTicks": 61000}})
    assert st.remaining_s == 60
    failed = elegoo.parse_sdcp_status(sdcp(0, 8, ErrorNumber=5))
    assert failed.status == Status.FAILED and "not for this printer" in failed.error


def test_cc2_status():
    raw = {"machine_status": {"status": 2, "sub_status": 2075, "progress": 45},
           "print_status": {"filename": "cube.gcode", "current_layer": 10, "total_layer": 100, "remaining_time_sec": 900,
                            "progress": 45, "state": "printing"},
           "extruder": {"temperature": 215.0, "target": 220}, "heater_bed": {"temperature": 58.5, "target": 60}}
    st = elegoo.parse_cc2_status(raw)
    assert st.status == Status.PRINTING and st.progress == 45 and st.remaining_s == 900 and st.job_name == "cube"
    raw["machine_status"]["sub_status"] = 2502
    assert elegoo.parse_cc2_status(raw).status == Status.PAUSED
    raw["machine_status"]["sub_status"] = 1405
    assert elegoo.parse_cc2_status(raw).status == Status.PREPARING
    raw["machine_status"] = {"status": 1, "sub_status": 0}
    raw["print_status"]["state"] = "complete"
    assert elegoo.parse_cc2_status(raw).status == Status.FINISHED
    raw["print_status"]["state"] = "cancelled"
    assert elegoo.parse_cc2_status(raw).status == Status.FAILED
    raw["print_status"] = {"filename": "", "state": "standby"}
    assert elegoo.parse_cc2_status(raw).status == Status.IDLE
    assert elegoo.parse_cc2_status({"machine_status": {"status": 14}}).status == Status.ERROR


def test_elegoo_discovery_answers():
    a = elegoo.parse_sdcp_hello(json.dumps({"Id": "x", "Data": {
        "Name": "Centauri Carbon", "MachineName": "ELEGOO Centauri Carbon", "BrandName": "ELEGOO",
        "MainboardIP": "192.168.1.40", "MainboardID": "abc123", "ProtocolVersion": "V3.0.0"}}).encode(), "192.168.1.40")
    assert a == {"kind": "elegoo", "host": "192.168.1.40", "serial": "abc123", "name": "Centauri Carbon",
                 "model": "Centauri Carbon", "protocol": "sdcp"}
    b = elegoo.parse_cc2_hello(json.dumps({"id": 0, "result": {"host_name": "CC2", "machine_model": "Centauri Carbon 2",
                                                                 "sn": "SN9", "token_status": 1, "lan_status": 1}}).encode(), "10.0.0.9")
    assert b["protocol"] == "cc2" and b["serial"] == "SN9" and b["needs_code"]
    assert discovery.needs_for(b) == ["access_code"]
    assert discovery.needs_for(a) == []
    assert elegoo.parse_sdcp_hello(b"not json", "1.2.3.4") is None
    assert elegoo.parse_cc2_hello(b'{"id":0}', "1.2.3.4") is None


class FakeSdcp:
    """A Centauri Carbon on a WebSocket: answers Cmd 0/1, pause/resume/stop and start, and video."""

    def __init__(self):
        self.job, self.machine = 13, 1
        self.got = []

    def status(self):
        return {"Status": sdcp(self.machine, self.job), "MainboardID": "mb1", "Topic": "sdcp/status/mb1"}

    async def handler(self, ws):
        async for raw in ws:
            msg = json.loads(raw)
            d = msg["Data"]
            self.got.append(d)
            cmd, rid = d["Cmd"], d["RequestID"]
            extra = {}
            if cmd == 1:
                await ws.send(json.dumps({"Attributes": {"Name": "Werkstatt CC", "MachineName": "ELEGOO Centauri Carbon",
                                                         "MainboardID": "mb1"}, "Topic": "sdcp/attributes/mb1"}))
            if cmd == 129:
                self.job = 6
            if cmd == 131:
                self.job = 13
            if cmd == 130:
                self.machine, self.job = 0, 8
            if cmd == 128:
                self.machine, self.job = 1, 16
            if cmd == 386:
                extra = {"VideoUrl": "127.0.0.1:3031/video"}
            await ws.send(json.dumps({"Data": {"Cmd": cmd, "Data": {"Ack": 0, **extra}, "RequestID": rid}, "Topic": "sdcp/response/mb1"}))
            if cmd in (0, 128, 129, 130, 131):
                await ws.send(json.dumps(self.status()))


def test_sdcp_adapter_end_to_end(monkeypatch, tmp_path):
    uploads, up_port = http_server(lambda path: {"code": "000000", "success": True})
    monkeypatch.setattr(elegoo, "CHUNK", 10)  # several chunks

    async def main():
        fake = FakeSdcp()
        async with serve(fake.handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(elegoo, "SDCP_PORT", port)
            rec = Recorder()
            ad = elegoo.ElegooAdapter({"host": "127.0.0.1", "serial": "mb1", "protocol": "sdcp"}, rec)
            await ad.start()
            try:
                await until(lambda: rec.last and rec.last.status == Status.PRINTING)
                assert rec.last.job_name == "benchy"
                assert (await ad.describe()) == {"name": "Werkstatt CC", "model": "Centauri Carbon", "serial": "mb1",
                                                 "protocol": "sdcp"}
                await ad.pause()
                await until(lambda: rec.last.status == Status.PAUSED)
                await ad.resume()
                await until(lambda: rec.last.status == Status.PRINTING)
                await ad.cancel()
                await until(lambda: rec.last.status == Status.FAILED)
                assert all(g["MainboardID"] == "mb1" for g in fake.got)
                cam = await ad.camera()
                assert cam == {"url": "http://127.0.0.1:3031/video", "format": "mjpeg", "label": "Elegoo"}
                # upload goes to the same port as the WebSocket; point it at the HTTP fake
                f = tmp_path / "part.gcode"
                f.write_bytes(b"G28\nG1 X10 Y10\nM104 S0\n")
                monkeypatch.setattr(elegoo, "SDCP_PORT", up_port)
                await ad.inner.upload(f, "part.gcode")
                monkeypatch.setattr(elegoo, "SDCP_PORT", port)
            finally:
                await ad.stop()
        return fake

    fake = run(main())
    posts = uploads.got
    assert len(posts) == 3 and all(p["path"] == "/uploadFile/upload" for p in posts)
    body = posts[0]["body"]
    assert b'name="Offset"' in body and b'name="S-File-MD5"' in body and b'filename="part.gcode"' in body
    assert b"\r\n10\r\n" in posts[1]["body"]  # second chunk starts at byte 10
    uploads.shutdown()


def test_sdcp_start_print_uploads_then_starts(monkeypatch, tmp_path):
    """start_print: file first (HTTP), then Cmd 128 with the file name."""
    async def main():
        fake = FakeSdcp()
        fake.machine, fake.job = 0, 0
        async with serve(fake.handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(elegoo, "SDCP_PORT", port)
            rec = Recorder()
            ad = elegoo.SdcpAdapter({"host": "127.0.0.1", "serial": "mb1"}, rec)

            async def no_upload(path, name):
                ad.uploaded = name
            ad.upload = no_upload
            await ad.start()
            try:
                await until(lambda: rec.last and rec.last.status == Status.IDLE)
                f = tmp_path / "a.gcode"
                f.write_text("G28\n")
                await ad.start_print(f, "a.gcode", {})
                await until(lambda: rec.last.status == Status.PREPARING)
                start = next(g for g in fake.got if g["Cmd"] == 128)
                assert start["Data"]["Filename"] == "a.gcode" and start["Data"]["StartLayer"] == 0
                assert ad.uploaded == "a.gcode"
            finally:
                await ad.stop()
    run(main())


def test_sdcp_offline_when_nothing_answers(monkeypatch):
    monkeypatch.setattr(elegoo, "SDCP_PORT", 1)
    from app.adapters import wsbase
    monkeypatch.setattr(wsbase, "RETRY_MIN_S", 0.05)

    async def main():
        rec = Recorder()
        ad = elegoo.SdcpAdapter({"host": "127.0.0.1", "serial": "x"}, rec)
        await ad.start()
        try:
            await until(lambda: rec.last and rec.last.status == Status.OFFLINE)
            with pytest.raises(AdapterError):
                await ad.pause()
        finally:
            await ad.stop()
    run(main())


# ----------------------------------------------------------------------------- Creality
def cr(**kw):
    return {"model": "K1C", "hostname": "K1C-2A3B", "nozzleTemp": "215.3", "targetNozzleTemp": 220, "bedTemp0": 60.1,
            "targetBedTemp0": 60, "boxTemp": 35, "printFileName": "/usr/data/printer_data/gcodes/vase.gcode",
            "printProgress": 40, "printLeftTime": 1800, "layer": 80, "TotalLayer": 200, "err": {"errcode": 0, "key": 0},
            **kw}


def test_creality_parse():
    st = creality.parse_status(cr(state=1))
    assert st.status == Status.PRINTING and st.progress == 40 and st.remaining_s == 1800
    assert st.job_name == "vase" and st.layer == 80 and st.nozzle_temp == 215.3 and st.chamber_temp == 35
    assert creality.parse_status(cr(state=5)).status == Status.PAUSED
    assert creality.parse_status(cr(state=2)).status == Status.FINISHED
    assert creality.parse_status(cr(state=4)).status == Status.FAILED
    assert creality.parse_status(cr(state=9)).status == Status.PREPARING
    assert creality.parse_status(cr(state=1, printProgress=100, printLeftTime=0)).status == Status.FINISHED
    assert creality.parse_status(cr(state=1, printProgress=100, printLeftTime=60)).status == Status.PRINTING
    idle = creality.parse_status(cr(state=0, printFileName=""))
    assert idle.status == Status.IDLE and idle.job_name is None
    err = creality.parse_status(cr(state=0, printFileName="", err={"errcode": 2052, "key": 101}))
    assert err.status == Status.ERROR and "2052" in err.error


def test_creality_models_and_file_paths():
    assert creality.model_name({"model": "F012"}) == "K2 Pro"
    assert creality.model_name({"model": "", "modelVersion": "printer hw ver:;F008"}) == "K2 Plus"
    assert creality.model_name({"model": "K1 Max_CFS-C"}) == "K1 Max"
    assert creality.is_webrtc({"model": "F008"}) and creality.is_webrtc({"model": "K1C", "webrtcSupport": 1})
    assert not creality.is_webrtc({"model": "K1"})
    k1 = {"retGcodeFileInfo": {"fileInfo": "/usr/data/printer_data/gcodes:a.gcode:123:;/usr/data/printer_data/gcodes:b.gcode:5:"}}
    assert creality.listed_path(k1, "b.gcode") == "/usr/data/printer_data/gcodes/b.gcode"
    k2 = {"retGcodeFileInfo2": [{"path": "/mnt/UDISK/printer_data/gcodes/c.gcode"}]}
    assert creality.listed_path(k2, "c.gcode") == "/mnt/UDISK/printer_data/gcodes/c.gcode"
    assert creality.listed_path(k2, "nope.gcode") is None


class FakeCreality:
    def __init__(self):
        self.state = 0
        self.sets = []

    async def handler(self, ws):
        await ws.send(json.dumps(cr(state=self.state, printFileName="")))
        await ws.send(json.dumps({"ModeCode": "heart_beat"}))
        async for raw in ws:
            if raw == "ok":
                self.sets.append("pong")
                continue
            msg = json.loads(raw)
            p = msg.get("params", {})
            if msg.get("method") == "set":
                self.sets.append(p)
                if "pause" in p:
                    self.state = 5 if p["pause"] else 1
                if "stop" in p:
                    self.state = 4
                if "opGcodeFile" in p:
                    self.state = 1
                await ws.send(json.dumps(cr(state=self.state)))
            elif p.get("reqGcodeFile"):
                await ws.send(json.dumps({"retGcodeFileInfo": {"fileInfo": "/usr/data/printer_data/gcodes:new.gcode:9:"}}))
            elif p.get("ReqPrinterPara"):
                await ws.send(json.dumps({"curPosition": "X:0 Y:0 Z:0"}))


def test_creality_adapter_end_to_end(monkeypatch, tmp_path):
    uploads, up_port = http_server(lambda path: {"code": 0})
    monkeypatch.setattr(creality, "HTTP_PORT", up_port)

    async def main():
        fake = FakeCreality()
        async with serve(fake.handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            monkeypatch.setattr(creality, "WS_PORT", port)
            rec = Recorder()
            ad = creality.CrealityAdapter({"host": "127.0.0.1"}, rec)
            await ad.start()
            try:
                await until(lambda: rec.last and rec.last.status == Status.IDLE)
                assert await ad.describe() == {"name": "K1C-2A3B", "model": "K1C"}
                await until(lambda: "pong" in fake.sets)  # heart_beat answered with "ok"
                f = tmp_path / "new.gcode"
                f.write_text("G28\n")
                await ad.start_print(f, "new.gcode", {})
                await until(lambda: rec.last.status == Status.PRINTING)
                assert {"opGcodeFile": "printprt:/usr/data/printer_data/gcodes/new.gcode"} in fake.sets
                await ad.pause()
                await until(lambda: rec.last.status == Status.PAUSED)
                await ad.resume()
                await until(lambda: rec.last.status == Status.PRINTING)
                await ad.cancel()
                await until(lambda: rec.last.status == Status.FAILED)
                assert (await ad.camera())["url"] == "http://127.0.0.1:8080/?action=stream"
                found = await creality.identify_creality("127.0.0.1")
                assert found == {"kind": "creality", "host": "127.0.0.1", "serial": "", "name": "K1C-2A3B", "model": "K1C"}
            finally:
                await ad.stop()

    run(main())
    up = uploads.got[0]
    assert up["path"] == "/upload/new.gcode" and b'name="file"; filename="new.gcode"' in up["body"]
    uploads.shutdown()


# ----------------------------------------------------------------------------- Anycubic
TOKEN = "0123456789abcdefFEDCBA9876543210XYZ"
SEALED = ("Flflkf1ymM53hi/N+v7pWSF2Tw60ni9VelZPmt/yzEUt2RLIRbspa+IPH/YnZJ0MO2TaGENqJGk5Rg/7W0yJq8r7wL5LWBvWbesmMAW"
          "ur5HHo5DCID7MDGRuUjCUiMnXbgtRVCxWVWWgzprEE+PQTA==")


def test_anycubic_sign_and_decrypt():
    # md5(md5("a"*16) + "1700000000000" + "abc123")
    assert anycubic.sign("a" * 32, 1700000000000, "abc123") == "4638ccbad169984d55483c652cdb3898"
    data = anycubic.decrypt_ctrl(SEALED, TOKEN, "r3plyT0ken456789")
    assert data == {"broker": "mqtts://192.168.1.77:9883", "username": "user1", "password": "pw1", "deviceId": "dev42"}


def test_anycubic_handshake_against_fake_printer(monkeypatch):
    def reply(path):
        if path.startswith("/info"):
            return {"modelId": 20025, "modelName": "Anycubic Kobra 3", "cn": "SER1", "ctrlType": "lan", "token": TOKEN,
                    "ctrlInfoUrl": "http://evil.example/ctrl", "fileUploadurl": "http://x/gcode_upload?s=t0k"}
        if path.startswith("/ctrl"):
            assert "sign=" in path and "nonce=" in path
            return {"code": 200, "data": {"info": SEALED, "token": "r3plyT0ken456789"}}
        return {}
    srv, port = http_server(reply)
    monkeypatch.setattr(anycubic, "INFO_PORT", port)
    hs = run(anycubic.handshake("127.0.0.1"))
    assert hs == {"broker_port": 9883, "username": "user1", "password": "pw1", "device_id": "dev42", "model_id": "20025",
                  "serial": "SER1", "model_name": "Anycubic Kobra 3"}
    # the ctrl request went to the printer we asked, not the host the device named
    assert any(g["path"].startswith("/ctrl") for g in srv.got)
    found = run(anycubic.identify_anycubic("127.0.0.1"))
    assert found == {"kind": "anycubic", "host": "127.0.0.1", "serial": "SER1", "name": "", "model": "Kobra 3", "lan_mode": True}
    srv.shutdown()


def test_anycubic_cloud_mode_explains_what_to_do(monkeypatch):
    srv, port = http_server(lambda p: {"modelId": 20025, "ctrlType": "cloud"})
    monkeypatch.setattr(anycubic, "INFO_PORT", port)
    with pytest.raises(AdapterError, match="LAN Mode"):
        run(anycubic.handshake("127.0.0.1"))
    srv.shutdown()


def test_anycubic_reports():
    raw = {}
    anycubic.merge_report(raw, "info", {"printerName": "Kobra", "state": "busy",
                                        "temp": {"curr_nozzle_temp": 200, "target_nozzle_temp": 210, "curr_hotbed_temp": 55,
                                                 "target_hotbed_temp": 60},
                                        "project": {"state": "printing", "pause": 0, "progress": 10, "curr_layer": 3,
                                                    "total_layers": 90, "remain_time": 45, "filename": "owl.gcode"}})
    st = anycubic.parse_report(raw)
    assert st.status == Status.PRINTING and st.remaining_s == 45 * 60 and st.job_name == "owl" and st.nozzle_target == 210
    anycubic.merge_report(raw, "print", {"progress": 55, "curr_layer": 40, "remain_time": 20})
    anycubic.merge_report(raw, "tempature", {"curr_nozzle_temp": 211, "curr_hotbed_temp": 60})
    st = anycubic.parse_report(raw)
    assert st.progress == 55 and st.layer == 40 and st.nozzle_temp == 211
    raw["project"]["pause"] = 1
    assert anycubic.parse_report(raw).status == Status.PAUSED
    raw["project"].update(pause=0, state="preheating")
    assert anycubic.parse_report(raw).status == Status.PREPARING
    raw["project"]["state"] = "stoped"
    assert anycubic.parse_report(raw).status == Status.FAILED
    anycubic.merge_report(raw, "info", {"state": "free", "project": None,
                                        "last_project": {"state": "finished", "filename": "owl.gcode", "progress": 100}})
    st = anycubic.parse_report(raw)
    assert st.status == Status.FINISHED and st.job_name == "owl"
    anycubic.merge_report(raw, "info", {"state": "free", "project": None, "last_project": None})
    assert anycubic.parse_report(raw).status == Status.IDLE


# ----------------------------------------------------------------------------- discovery / identify
def test_identify_finds_fake_creality(monkeypatch):
    async def main():
        fake = FakeCreality()
        async with serve(fake.handler, "127.0.0.1", 0) as server:
            monkeypatch.setattr(discovery, "CREALITY_PORT", server.sockets[0].getsockname()[1])
            monkeypatch.setattr(creality, "WS_PORT", server.sockets[0].getsockname()[1])
            monkeypatch.setattr(discovery, "BAMBU_PORT", 1)
            return await discovery.identify("127.0.0.1")
    found = run(main())
    assert found["kind"] == "creality" and found["model"] == "K1C"


def test_identify_finds_fake_elegoo_over_udp(monkeypatch):
    """A printer answering the M99999 probe on UDP is found as Elegoo."""
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.settimeout(5)

    def answer():
        for _ in range(2):
            try:
                data, addr = sock.recvfrom(1024)
            except OSError:
                return
            if data == b"M99999":
                sock.sendto(json.dumps({"Id": "1", "Data": {"Name": "CC", "MachineName": "Centauri Carbon",
                                                             "BrandName": "ELEGOO", "MainboardID": "m9",
                                                             "MainboardIP": "127.0.0.1"}}).encode(), addr)
    threading.Thread(target=answer, daemon=True).start()
    monkeypatch.setattr(elegoo, "SDCP_DISCOVERY_PORT", port)
    found = run(elegoo.identify_elegoo("127.0.0.1"))
    sock.close()
    assert found["kind"] == "elegoo" and found["serial"] == "m9" and found["protocol"] == "sdcp"


def test_anycubic_adapter_commands_and_reports():
    class FakeMqtt:
        def __init__(self):
            self.sent = []

        def publish(self, topic, payload):
            self.sent.append((topic, json.loads(payload)))

    rec = Recorder()
    ad = anycubic.AnycubicAdapter({"host": "10.0.0.5"}, rec)
    ad.hs = {"model_id": "20025", "device_id": "dev42", "serial": "S", "model_name": "Anycubic Kobra 3"}
    ad._client = FakeMqtt()
    run(ad.pause())
    run(ad.cancel())
    topic, msg = ad._client.sent[0]
    assert topic == "anycubic/anycubicCloud/v1/web/printer/20025/dev42/print"
    assert msg["type"] == "print" and msg["action"] == "pause" and msg["data"] == {"taskid": "-1"}
    assert ad._client.sent[1][1]["action"] == "stop"
    ad._handle("info", {"type": "info", "data": {"state": "busy", "printerName": "Kobra i kælderen",
                                                 "project": {"state": "printing", "progress": 5, "filename": "x.gcode"}}})
    assert rec.last.status == Status.PRINTING
    ad._handle("status", {"type": "status", "state": "free", "data": None})
    assert ad._client.sent[-1][1]["type"] == "info" and ad._client.sent[-1][1]["action"] == "query"
    ad._handle("info", {"type": "info", "data": {"state": "free", "project": None,
                                                 "last_project": {"state": "finished", "filename": "x.gcode"}}})
    assert rec.last.status == Status.FINISHED and rec.last.job_name == "x"
    assert run(ad.describe()) == {"name": "Kobra i kælderen", "model": "Kobra 3", "serial": "S"}


def test_brand_cameras_reach_the_camera_module(monkeypatch):
    from app.camera import service

    class Ad:
        def __init__(self, info):
            self.info = info

        async def camera(self):
            return self.info

    cam = run(service.adapter_camera(Ad({"url": "http://1.2.3.4:3031/video", "format": "mjpeg", "label": "Elegoo"})))
    assert cam.available and cam.kind == "mjpeg" and cam.label == "Elegoo camera"
    page = run(service.adapter_camera(Ad({"url": "http://1.2.3.4:8000/", "format": "webpage", "label": "Creality"})))
    assert not page.available and 'href="http://1.2.3.4:8000/"' in page.reason
    monkeypatch.setattr(service, "ffmpeg_path", lambda: None)
    flv = run(service.adapter_camera(Ad({"url": "http://1.2.3.4:18088/flv", "format": "ffmpeg", "label": "Anycubic"})))
    assert not flv.available and "ffmpeg" in flv.reason
    monkeypatch.setattr(service, "ffmpeg_path", lambda: "/usr/bin/ffmpeg")
    flv = run(service.adapter_camera(Ad({"url": "http://1.2.3.4:18088/flv", "format": "ffmpeg", "label": "Anycubic"})))
    assert flv.available and flv.source.url.endswith("/flv")
    assert not run(service.adapter_camera(Ad(None))).available
