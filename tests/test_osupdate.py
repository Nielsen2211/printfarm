"""System updates (Raspberry Pi OS / Debian / Fedora + Pi bootloader): the root helper's pure parts, the API end to end
with a fake helper (tests/fake_osupdate), and the Spoolmill release check for installer/Docker installs."""
import subprocess
import importlib.machinery
import importlib.util
import io
import json
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.osupdate import service as os_service
from app.system import updater as up

ROOT = Path(__file__).resolve().parent.parent
FAKE = Path(__file__).parent / "fake_osupdate" / "printfarm-osupdate"


def load_helper():
    path = ROOT / "packaging" / "osupdate" / "printfarm-osupdate"
    loader = importlib.machinery.SourceFileLoader("osupdate_helper", str(path))
    spec = importlib.util.spec_from_loader("osupdate_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


H = load_helper()


# ------------------------------------------------------------------ the root helper (pure parts)
APT = """NOTE: This is only a simulation!
Reading package lists...
Calculating upgrade...
The following packages will be upgraded:
  libssl3 openssl raspi-firmware
Inst libssl3 [3.0.15-1~deb12u1] (3.0.16-1~deb12u1 Debian-Security:12/stable-security [arm64])
Inst openssl [3.0.15-1~deb12u1] (3.0.16-1~deb12u1 Debian-Security:12/stable-security [arm64]) []
Inst raspi-firmware [1:1.20240529-1] (1:1.20241126-1 Raspberry Pi Foundation:stable [all])
Inst linux-image-6.6.62+rpt-rpi-2712 (1:6.6.62-1+rpt1 Raspberry Pi Foundation:stable [arm64])
Remv oldpkg [1.0]
Conf libssl3 (3.0.16-1~deb12u1 Debian-Security:12/stable-security [arm64])
"""


def test_helper_reads_apt_simulation():
    r = H.parse_apt_simulation(APT)
    names = [p["name"] for p in r["packages"]]
    assert names == ["libssl3", "openssl", "raspi-firmware", "linux-image-6.6.62+rpt-rpi-2712"]
    assert r["packages"][0] == {"name": "libssl3", "from": "3.0.15-1~deb12u1", "to": "3.0.16-1~deb12u1", "new": False,
                                "security": True}
    assert not r["packages"][2]["security"]
    assert r["packages"][3]["new"] and r["packages"][3]["from"] == ""
    assert r["removed"] == ["oldpkg"]
    assert H.parse_apt_simulation("Reading package lists...\n0 upgraded, 0 newly installed.") == {"packages": [], "removed": []}


def test_helper_reads_dnf_and_eeprom():
    dnf = "\nkernel.x86_64    6.11.4-301.fc41    updates\nnano.x86_64   8.2-1.fc41   updates\nObsoleting Packages\nfoo.noarch 1 updates\n"
    assert [p["name"] for p in H.parse_dnf_check(dnf)] == ["kernel", "nano"]
    text = """BOOTLOADER: update available
   CURRENT: Thu 18 Apr 13:07:39 UTC 2024 (1713445659)
    LATEST: Tue 25 Jun 13:04:28 UTC 2024 (1719320668)
   RELEASE: default (/lib/firmware/raspberrypi/bootloader-2712/default)
"""
    e = H.parse_eeprom(text)
    assert e["available"] and e["current"]["at"] == 1713445659 and e["latest"]["text"].startswith("Tue 25 Jun")
    assert H.parse_eeprom("BOOTLOADER: up to date\n   CURRENT: x (1)\n    LATEST: x (1)\n")["available"] is False
    assert H.parse_eeprom("rpi-eeprom-update: not a Raspberry Pi") is None


def test_helper_knows_when_a_restart_is_needed():
    assert H.needs_reboot(["nano", "raspi-firmware"])
    assert H.needs_reboot(["linux-image-6.6.62+rpt-rpi-2712"])
    assert H.needs_reboot(["libc6"])
    assert not H.needs_reboot(["nano", "openssl", "libc6-dev"])


def test_helper_takes_no_package_names(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(H, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(H, "STATE", str(tmp_path / "state.json"))
    assert H.main(["x", "rm -rf /"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "unknown_command"


# ------------------------------------------------------------------ API with the fake helper
@pytest.fixture()
def fake(tmp_path, monkeypatch):
    state = tmp_path / "machine.json"
    monkeypatch.setenv("SPOOLMILL_OSUPDATE_HELPER", str(FAKE))
    monkeypatch.setenv("OSUPDATE_FAKE", str(state))
    monkeypatch.setattr(os_service, "_platform_reason", lambda system, kind: None)
    monkeypatch.setattr(os_service, "POLL_S", 0.05)
    monkeypatch.setattr(simulator, "TICK_S", 0.05)

    def machine(**values):
        st = json.loads(state.read_text()) if state.exists() else {}
        if values:
            st.update(values)
            state.write_text(json.dumps(st))
        return st
    return machine


@pytest.fixture()
def client(tmp_path, fake):
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        yield c


def until(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_status_and_check(client, fake):
    s = client.get("/api/osupdate").json()
    assert s["supported"] and s["raspberry_pi"] and s["model"].startswith("Raspberry Pi 5")
    assert s["count"] == 0 and s["checked_at"] is None
    s = client.post("/api/osupdate/check").json()
    assert s["package_count"] == 3 and s["security_count"] == 1 and s["eeprom"]["available"]
    assert s["count"] == 4 and s["checked_at"]
    # remembered across a restart, in a file the backups skip
    assert (Path(client.app.state.osupdate.file)).name.startswith(".")


def test_check_failure_is_explained(client, fake):
    fake(offline=True)
    r = client.post("/api/osupdate/check")
    assert r.status_code == 409 and "internet" in r.json()["detail"]
    assert "internet" in client.get("/api/osupdate").json()["check_error"]


def test_install_follows_progress_then_offers_restart(client, fake):
    client.post("/api/osupdate/check")
    s = client.post("/api/osupdate/install", json={"eeprom": True}).json()
    assert s["running"]
    assert client.post("/api/osupdate/install").status_code == 409   # already running
    until(lambda: not client.get("/api/osupdate").json()["running"])
    s = client.get("/api/osupdate").json()
    assert s["progress"]["ok"] and s["progress"]["changed_count"] == 3
    assert s["count"] == 0 and s["reboot_required"]
    assert fake()["eeprom_asked"] is True
    assert client.post("/api/osupdate/reboot").json() == {"rebooting": True}
    assert fake()["rebooted"]


def test_never_while_printing(client, fake):
    client.post("/api/osupdate/check")
    pid = client.post("/api/printers", json={"name": "Bambu i stuen", "kind": "simulator", "config": {"speed": 1}}).json()["id"]
    client.post(f"/api/printers/{pid}/print", files={"file": ("krog.3mf", b"x")}, data={"options": '{"duration_s": 3600}'})
    until(lambda: next(p for p in client.get("/api/printers").json() if p["id"] == pid)["state"]["status"] == "printing")
    assert client.get("/api/osupdate").json()["busy"] == ["Bambu i stuen"]
    r = client.post("/api/osupdate/install")
    assert r.status_code == 409 and "Bambu i stuen" in r.json()["detail"]
    r = client.post("/api/osupdate/reboot")
    assert r.status_code == 409 and "never restarted" in r.json()["detail"]
    assert not any(c[0] in ("install", "reboot") for c in fake()["calls"])


def test_settings_and_danish(client, fake):
    assert client.put("/api/osupdate/settings", json={"auto_check": False}).json()["auto_check"] is False
    fake(offline=True)
    r = client.post("/api/osupdate/check", headers={"X-Lang": "da"})
    assert "internetforbindelsen" in r.json()["detail"]


def test_without_helper_it_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.delenv("SPOOLMILL_OSUPDATE_HELPER", raising=False)
    monkeypatch.setattr(os_service, "_platform_reason", lambda system, kind: None)
    monkeypatch.setattr(os_service.helper, "INSTALLED", tmp_path / "nope")
    monkeypatch.setattr(os_service.helper, "PACKAGED", tmp_path / "nope2")
    with TestClient(create_app(tmp_path / "data")) as c:
        s = c.get("/api/osupdate").json()
        assert not s["supported"] and s["reason"] == "no_helper" and "install.sh" in s["install_cmd"] and s["count"] == 0
        assert c.post("/api/osupdate/install").status_code == 409


def test_not_offered_on_windows_mac_or_docker():
    assert os_service._platform_reason("Windows", "windows") == "not_linux"
    assert os_service._platform_reason("Darwin", "macos") == "not_linux"
    assert os_service._platform_reason("Linux", "docker") == "docker"


# ------------------------------------------------------------------ Spoolmill release check (installers, Docker)
def test_version_compare():
    assert up.newer("v0.3.0", "0.2.0") and up.newer("0.10.0", "0.9.9") and up.newer("v1.0", "0.9")
    assert not up.newer("v0.2.0", "0.2.0") and not up.newer("", "0.2.0") and not up.newer("v0.1.9", "0.2.0")


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_release_check(tmp_path):
    u = up.Updater(tmp_path, kind="windows")
    u.urlopen = lambda req, timeout: _Resp(json.dumps({"tag_name": "v9.1.0", "html_url": "https://example.invalid/r",
                                                       "body": "## What's new\n- Firmware updates\n- Update icon\n"}).encode())
    r = u.check_any()
    assert r["available"] and r["new_version"] == "9.1.0" and r["url"] == "https://example.invalid/r"
    assert [c["title"] for c in r["changes"]] == ["Firmware updates", "Update icon"]

    def no_release(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    u.urlopen = no_release
    assert u.check_any()["available"] is False


def test_notice_tells_the_icon_what_kind_of_install(tmp_path):
    with TestClient(create_app(tmp_path / "data")) as c:
        n = c.get("/api/system/notice").json()
        assert n["version"] and n["install"] in ("git", "docker", "manual", "package", "windows", "macos")


def test_notice_says_when_spoolmill_last_looked_for_a_new_version(tmp_path):
    # "Check for updates" in the update dialog shows "Last checked ...", even when nothing new was found.
    with TestClient(create_app(tmp_path / "data")) as c:
        assert c.get("/api/system/notice").json()["checked_at"] is None
        c.app.state.system.updater.last_check = {"checked_at": 1765360000.0, "available": False}
        n = c.get("/api/system/notice").json()
        assert n["checked_at"] == 1765360000.0 and n["update"] is None


def test_openscad_repos_fall_back_to_debian_on_a_pi():
    trixie = {"ID": "debian", "VERSION_ID": "13"}
    assert H.openscad_repos(trixie, raspberry=True) == ["Raspbian_13", "Debian_13"]
    assert H.openscad_repos(trixie, raspberry=False) == ["Debian_13"]
    assert H.openscad_repos({"ID": "raspbian", "ID_LIKE": "debian", "VERSION_ID": "12"}, False)[0] == "Raspbian_12"
    assert H.openscad_repos({"ID": "ubuntu", "VERSION_ID": "24.04"}, False) == ["xUbuntu_24.04"]
    assert H.openscad_repos({"ID": "fedora", "VERSION_ID": "41"}, False) == []


def test_apt_error_picks_the_line_that_says_what_failed():
    r = subprocess.CompletedProcess([], 100, stdout="Reading package lists...\n", stderr=(
        "E: Failed to fetch https://x/lib3mf-v2-dev.deb  File has unexpected size (1 != 2). Mirror sync in progress?\n"
        "E: Unable to fetch some archives, maybe run apt-get update or try with --fix-missing?\n"))
    assert "unexpected size" in H.apt_error(r)
