"""Settings, profiles, modules, setup wizard API, connection test and discovery parsing."""
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.discovery import parse_ssdp
from app.main import create_app
from app.settings import MODULES, Module, register_module


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    with TestClient(create_app(tmp_path)) as c:
        yield c


def test_defaults_follow_profile(client):
    s = client.get("/api/settings").json()
    assert s["setup.done"] is False and s["profile"] == "hobby"
    assert s["modules.queue"] is True and s["modules.business"] is False
    client.put("/api/settings", json={"profile": "farm"})
    s = client.get("/api/settings").json()
    assert s["modules.business"] is True and s["modules.rounds"] is True


def test_setup_saves_choices(client):
    r = client.post("/api/setup", json={"profile": "business", "farm_name": " Nordic Prints ", "printer_count": 5,
                                         "modules": {"queue": True, "business": False}})
    s = r.json()
    assert s["setup.done"] is True and s["farm_name"] == "Nordic Prints" and s["printer_count"] == 5
    assert s["modules.business"] is False  # explicit choice beats the profile default
    mods = {m["id"]: m for m in client.get("/api/modules").json()}
    assert mods["queue"]["enabled"] and not mods["business"]["enabled"]
    assert client.post("/api/setup", json={"profile": "nope"}).status_code == 400


def test_register_module(client):
    register_module(Module("demo_feature", "Demo", "Test", ("hobby",), ready=True))
    try:
        mods = {m["id"]: m for m in client.get("/api/modules").json()}
        assert mods["demo_feature"]["ready"] and mods["demo_feature"]["enabled"]
    finally:
        MODULES.pop("demo_feature")


def test_connection_test(client):
    assert client.post("/api/printers/test", json={"kind": "simulator", "config": {}}).json()["ok"] is True
    r = client.post("/api/printers/test", json={"kind": "moonraker", "config": {"host": "127.0.0.1:1"}}).json()
    assert r["ok"] is False and r["error"]
    assert client.post("/api/printers/test", json={"kind": "nope"}).status_code == 400


def test_demo_add_and_remove(client):
    client.post("/api/printers", json={"name": "Real", "kind": "moonraker", "enabled": False, "config": {"host": "x"}})
    assert client.post("/api/demo", json={"count": 10}).json()["added"] == 10
    ps = client.get("/api/printers").json()
    assert len(ps) == 11 and {p["group"] for p in ps if p["kind"] == "simulator"} == {"Workshop", "Garage"}
    assert client.delete("/api/demo").status_code == 204
    assert [p["name"] for p in client.get("/api/printers").json()] == ["Real"]


def test_parse_ssdp():
    msg = (b"NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\nServer: Buildroot/2018.02-rc3 UPnP/1.0 ssdpd/1.8\r\n"
           b"Location: 192.168.1.42\r\nNT: urn:bambulab-com:device:3dprinter:1\r\nUSN: 01P00A123456789\r\n"
           b"DevModel.bambu.com: C12\r\nDevName.bambu.com: Min P1S\r\nDevConnect.bambu.com: lan\r\n\r\n")
    assert parse_ssdp(msg, "192.168.1.42") == {"kind": "bambu", "host": "192.168.1.42", "serial": "01P00A123456789",
                                                "name": "Min P1S", "model": "P1S"}
    assert parse_ssdp(b"NOTIFY * HTTP/1.1\r\nUSN: x\r\n", "1.2.3.4") is None
