"""Printer firmware: versions, newer versions from the makers, updating safely, printer-network internet."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.adapters.bambu import parse_versions
from app.adapters.fwutil import find_version
from app.adapters.moonraker import parse_update_status
from app.adapters.octoprint import parse_softwareupdate
from app.firmware import service as fw_service
from app.firmware import sources
from app.main import create_app
from tests.test_queue_api import add_sim, printer, until


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(fw_service, "POLL_S", 0.05)
    monkeypatch.setattr(fw_service, "INTERNET_TICK_S", 0.1)
    return create_app(tmp_path)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------- pure parsing
def test_versions_compare():
    assert sources.version_key("01.08.02.00") == (1, 8, 2, 0)
    assert sources.version_key("v6.4.0+12345") == (6, 4, 0)
    assert sources.is_newer("01.09.00.00", "01.08.02.00") is True
    assert sources.is_newer("6.4.0", "v6.4.0") is False
    assert sources.is_newer("6.4.1", "6.4") is True
    assert sources.is_newer(None, "1.0") is None and sources.is_newer("x", "1.0") is None


def test_bambu_models_and_release_history():
    assert sources.bambu_family("X1 Carbon") == "x1"
    assert sources.bambu_family("X1E") == "x1e"
    assert sources.bambu_family("P1S") == "p1" and sources.bambu_family("p1p") == "p1"
    assert sources.bambu_family("A1 mini") == "a1-mini" and sources.bambu_family("A1") == "a1"
    assert sources.bambu_family("H2D Pro") == "h2d-pro" and sources.bambu_family("H2D") == "h2d"
    assert sources.bambu_family("Ender 3") is None
    assert sources.bambu_info("H2S")["storage"] == "usb" and sources.bambu_info("P1S")["storage"] == "sd"
    page = """<h2 id="h-01080200-20250320">01.08.02.00 (20250320)</h2><p>AMS 00.00.06.49</p>
      <h2 id="h-0107000020241105">01.07.00.00 (20241105)</h2>
      <h3>Release 01.09.00.00 <span>(2025-10-01)</span></h3><h2>00.00.07.10 AMS</h2>"""
    assert sources.parse_bambu_history(page) == {"version": "01.09.00.00", "date": "2025-10-01"}
    assert sources.parse_bambu_history("<h2 id='h-01020000-20250101'>x</h2>") == {"version": "01.02.00.00", "date": "2025-01-01"}
    assert sources.parse_bambu_history("<p>nothing</p>") is None


def test_prusa_release_asset():
    rel = {"tag_name": "v6.4.0", "published_at": "2025-11-02T10:00:00Z", "html_url": "https://x/rel", "assets": [
        {"name": "COREONE_firmware_6.4.0.bbf", "browser_download_url": "https://x/c1"},
        {"name": "MK4S_MK4_MK3.9S_MK3.9_firmware_6.4.0.bbf", "browser_download_url": "https://x/mk4"},
        {"name": "MINI_firmware_6.4.0.bbf", "browser_download_url": "https://x/mini"},
        {"name": "MINI_firmware_6.4.0_boot.bbf", "browser_download_url": "https://x/miniboot"},
        {"name": "XL_firmware_6.4.0.bbf", "browser_download_url": "https://x/xl"}]}
    assert sources.parse_prusa_release(rel, "MK4S")["file_url"] == "https://x/mk4"
    assert sources.parse_prusa_release(rel, "Original Prusa MINI+")["file_url"] == "https://x/mini"
    assert sources.parse_prusa_release(rel, "Core One")["file_url"] == "https://x/c1"
    r = sources.parse_prusa_release(rel, "XL")
    assert r["version"] == "6.4.0" and r["date"] == "2025-11-02" and r["file_name"] == "XL_firmware_6.4.0.bbf"
    assert sources.parse_prusa_release({**rel, "prerelease": True}, "XL") is None
    assert sources.source_key("prusalink", "MK3S") is None and sources.source_key("prusalink", "MK4") == "prusa:MK4"


def test_moonraker_update_status():
    st = {"busy": False, "version_info": {
        "system": {"package_count": 3, "package_list": ["a", "b", "c"]},
        "moonraker": {"configured_type": "git_repo", "version": "v0.9.3-10", "remote_version": "v0.9.3-14",
                      "commits_behind_count": 4, "is_valid": True, "is_dirty": False},
        "klipper": {"configured_type": "git_repo", "version": "v0.13.0-1", "remote_version": "v0.13.0-1",
                    "commits_behind": [], "is_valid": True, "is_dirty": False},
        "mainsail": {"configured_type": "web", "version": "v2.12.0", "remote_version": "v2.13.0", "is_valid": True},
        "mine": {"configured_type": "git_repo", "version": "v1", "remote_version": "v2", "is_valid": True, "is_dirty": True}}}
    fw = parse_update_status(st)
    by = {c["id"]: c for c in fw["components"]}
    assert [c["id"] for c in fw["components"]][:3] == ["klipper", "moonraker", "mainsail"]
    assert by["klipper"]["update"] is False and by["moonraker"]["update"] and by["moonraker"]["can_install"]
    assert by["mainsail"]["latest"] == "v2.13.0" and by["mainsail"]["can_install"]
    assert by["system"]["update"] and by["system"]["packages"] == 3 and by["system"]["name"] == "System packages"
    assert by["mine"]["update"] and not by["mine"]["can_install"] and by["mine"]["note"] == "changed"


def test_octoprint_softwareupdate():
    r = {"status": "updateAvailable", "busy": False, "information": {
        "octoprint": {"displayName": "OctoPrint", "displayVersion": "1.10.2", "updateAvailable": True, "updatePossible": True,
                      "information": {"local": {"name": "1.10.2"}, "remote": {"name": "1.11.0"}}},
        "bedlevel": {"displayName": "Bed Level", "displayVersion": "0.3", "updateAvailable": False, "updatePossible": True,
                     "information": {"local": {"name": "0.3"}, "remote": {"name": "0.3"}}}}}
    fw = parse_softwareupdate(r)
    assert fw["components"][0]["id"] == "octoprint" and fw["components"][0]["latest"] == "1.11.0"
    assert fw["components"][0]["can_install"] and fw["components"][1]["update"] is False
    assert parse_softwareupdate({"status": "inProgress", "information": {}})["busy"]


def test_bambu_versions():
    mods = [{"name": "ota", "sw_ver": "01.08.02.00"}, {"name": "mc", "sw_ver": "00.00.30"},
            {"name": "ams/0", "sw_ver": "00.00.06.49"}, {"name": "ams/1", "sw_ver": "00.00.06.49"}]
    fw = parse_versions(mods)
    assert [(c["id"], c["name"]) for c in fw["components"]] == [("ota", "Printer"), ("ams/0", "AMS 1"), ("ams/1", "AMS 2")]
    assert fw["components"][0]["latest"] is None and not fw["components"][0]["can_install"]
    fw = parse_versions(mods, {"new_ver_list": [{"name": "ota", "cur_ver": "01.08.02.00", "new_ver": "01.09.00.00"}]})
    assert fw["components"][0]["latest"] == "01.09.00.00" and fw["components"][0]["update"] is True


def test_find_version_on_screen_printers():
    assert find_version({"Attributes": {"FirmwareVersion": "V1.1.29"}}) == "V1.1.29"
    assert find_version({"modelVersion": "printer hw ver:;printer sw ver:1.3.3.46;DWIN hw ver:CR4;"}) == "1.3.3.46"
    assert find_version({"softVersion": "V1.4.4"}) == "V1.4.4"
    assert find_version({"nozzleTemp": 20}, {"firmware_version": "2.3.9"}) == "2.3.9"
    assert find_version({}) == ""


# ---------------------------------------------------------------- service with demo printers
def fw(client, pid):
    return client.get(f"/api/firmware/printers/{pid}").json()


def test_check_and_update_a_printer(client, app):
    pid = add_sim(client, firmware_version="2.1.0", firmware_latest="2.2.0", firmware_seconds=0.3)
    assert fw(client, pid)["error"] == "never"
    p = client.post("/api/firmware/check", json={"printer_id": pid}).json()
    c = p["components"][0]
    assert (c["version"], c["latest"], c["update"], c["can_install"]) == ("2.1.0", "2.2.0", True, True)
    assert p["method"] == "printfarm" and p["updates"] == 1
    s = client.get("/api/firmware/summary").json()
    assert s["updates"] == 1 and s["items"][0]["latest"] == "2.2.0" and s["items"][0]["href"] == "#/firmware"
    view = until(lambda: printer(client, pid)["firmware"])
    assert view["updates"] == 1 and view["latest"] == "2.2.0" and view["version"] == "2.1.0"

    r = client.post(f"/api/firmware/printers/{pid}/update", json={"ids": []})
    assert r.status_code == 200, r.text
    assert r.json()["job"]["state"] == "running"
    # the queue keeps away while it updates
    ok, why = app.state.manager.can_start(pid)
    assert not ok and why == "Updating firmware"
    assert client.post(f"/api/firmware/printers/{pid}/update", json={}).status_code == 409
    done = until(lambda: (j := fw(client, pid)["job"]) and j["state"] != "running" and fw(client, pid))
    assert done["job"]["state"] == "done", done["job"]
    assert done["components"][0]["version"] == "2.2.0" and done["updates"] == 0
    assert app.state.manager.can_start(pid)[0]
    log = client.get("/api/firmware").json()["log"]
    assert log[0]["ok"] and log[0]["from"] == "2.1.0" and log[0]["to"] == "2.2.0"
    assert client.get("/api/firmware/summary").json()["updates"] == 0


def test_never_while_printing(client):
    pid = add_sim(client, initial="printing", speed=1, firmware_latest="9.0.0")
    client.post("/api/firmware/check", json={"printer_id": pid})
    r = client.post(f"/api/firmware/printers/{pid}/update", json={})
    assert r.status_code == 409 and "printing" in r.json()["detail"]
    assert fw(client, pid)["printing"] is True


def test_nothing_to_update(client):
    pid = add_sim(client)
    client.post("/api/firmware/check", json={"printer_id": pid})
    assert fw(client, pid)["components"][0]["update"] is False
    assert client.post(f"/api/firmware/printers/{pid}/update", json={}).status_code == 409


def test_notified_once_per_version(client, app):
    seen = []
    app.state.manager.events.subscribe(lambda e, pid, d: seen.append((e, d)) if e == "firmware_available" else None)
    pid = add_sim(client, firmware_latest="3.0.0")
    for _ in range(2):
        client.post("/api/firmware/check", json={"printer_id": pid})
    assert len(seen) == 1 and seen[0][1]["latest"] == "3.0.0" and seen[0][1]["name"] == "S1"


def test_check_all_and_settings(client):
    a = add_sim(client, "A", firmware_latest="2.5.0")
    b = add_sim(client, "B")
    o = client.post("/api/firmware/check", json={}).json()
    names = {p["name"]: p for p in o["printers"]}
    assert names["A"]["updates"] == 1 and names["B"]["updates"] == 0 and o["summary"]["updates"] == 1
    assert client.put("/api/firmware/settings", json={"auto_check": False}).json() == {"auto_check": False}
    assert client.get("/api/firmware").json()["auto_check"] is False
    assert a and b


def test_update_file_onto_printer_storage(client, app):
    pid = add_sim(client)
    adapter = app.state.manager.printers[pid].adapter
    assert client.post(f"/api/firmware/printers/{pid}/file", files={"file": ("X1C_01.09.zip", b"PK..")}).status_code == 409
    adapter.firmware_method = "storage"
    r = client.post(f"/api/firmware/printers/{pid}/file", files={"file": ("X1C_01.09.zip", b"PK..")})
    assert r.status_code == 200, r.text
    assert r.json()["copy"]["state"] == "done" and r.json()["copy"]["where"] == "sd"
    assert adapter.files_received == ["X1C_01.09.zip"]
    bad = client.post(f"/api/firmware/printers/{pid}/file", files={"file": ("evil.sh", b"#!")})
    assert bad.status_code == 409
    assert fw_service.safe_name("../../x/Y.bin") == "Y.bin"


def test_latest_is_cached_and_bambu_component_filled(app):
    calls = []

    async def fake(kind, model):
        calls.append((kind, model))
        return {"version": "01.09.00.00", "date": "2025-10-01", **sources.bambu_info(model)}
    svc = app.state.firmware
    svc.fetch = fake

    async def run():
        a = await svc.latest("bambu", "P1S")
        b = await svc.latest("bambu", "P1P")  # same family, from the cache
        c = await svc.latest("moonraker", "")
        return a, b, c
    a, b, c = asyncio.run(run())
    assert a["version"] == b["version"] == "01.09.00.00" and c is None and calls == [("bambu", "P1S")]
    assert a["download_url"].endswith("/firmware-download/p1")


def test_dismiss_a_version(client, app):
    pid = add_sim(client, firmware_latest="2.2.0")
    app.state.manager.printers[pid].adapter.firmware_method = "storage"
    client.post("/api/firmware/check", json={"printer_id": pid})
    assert fw(client, pid)["updates"] == 1
    assert client.post(f"/api/firmware/printers/{pid}/dismiss", json={"version": "2.2.0"}).json()["updates"] == 0
    assert client.post(f"/api/firmware/printers/{pid}/dismiss", json={"version": None}).json()["updates"] == 1


# ---------------------------------------------------------------- printer network: internet for a while
class FakePrefs(dict):
    def get(self, k, d=None):
        return super().get(k, d)


class FakePrinterNet:
    def __init__(self):
        self.prefs = FakePrefs(internet=False)
        self.calls = []

    def subnet(self):
        return "10.42.0.0/24"

    async def set_internet(self, on):
        self.calls.append(on)
        self.prefs["internet"] = on


def test_printer_network_internet(client, app):
    net = FakePrinterNet()
    app.state.printernet = net
    pid = add_sim(client, host="10.42.0.17", firmware_latest="2.2.0")
    other = add_sim(client, "Outside", host="192.168.1.20")
    client.post("/api/firmware/check", json={"printer_id": pid})
    p = fw(client, pid)
    assert p["internet"] == {"subnet": "10.42.0.0/24", "on": False, "until": None}
    assert fw(client, other)["internet"] is None
    r = client.post(f"/api/firmware/printers/{pid}/update", json={})
    assert r.status_code == 409 and "internet" in r.json()["detail"]

    r = client.post("/api/firmware/internet", json={"minutes": 30})
    assert r.status_code == 200 and r.json()["on"] and r.json()["until"] > time.time() + 25 * 60
    assert net.calls == [True]
    assert client.post(f"/api/firmware/printers/{pid}/update", json={}).status_code == 200
    client.post("/api/firmware/internet", json={"minutes": 0})
    assert net.calls == [True, False] and fw(client, pid)["internet"]["on"] is False


def test_internet_left_alone_when_owner_keeps_it_on(client, app):
    net = FakePrinterNet()
    net.prefs["internet"] = True
    app.state.printernet = net
    client.post("/api/firmware/internet", json={"minutes": 30})
    client.post("/api/firmware/internet", json={"minutes": 0})
    assert net.calls == []


def test_internet_closes_by_itself(client, app):
    net = FakePrinterNet()
    app.state.printernet = net
    client.post("/api/firmware/internet", json={"minutes": 30})
    app.state.firmware.prefs.update({"internet_until": time.time() - 1})
    until(lambda: net.calls == [True, False])


def test_needs_no_printer_network(client):
    assert client.get("/api/firmware").json()["internet"] is None
    assert client.post("/api/firmware/internet", json={"minutes": 30}).status_code == 409
