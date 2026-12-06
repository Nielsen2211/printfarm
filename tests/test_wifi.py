"""Wi-Fi and the SSH setup menu: the root helper's pure parts, /api/wifi with a fake helper (tests/fake_wifi), the local
admin key the menu uses, and the menu's own pure parts (QR code, Danish texts, finding the install)."""
import ast
import importlib.machinery
import importlib.util
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FAKE = Path(__file__).parent / "fake_wifi" / "printfarm-wifi"


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


W = load("wifi_helper", ROOT / "packaging" / "setup" / "printfarm-wifi")
M = load("setup_menu", ROOT / "packaging" / "setup" / "printfarm-setup")


# ------------------------------------------------------------------ the root helper
def test_terse_lines_unescape_colons():
    assert W.split_terse(r"*:My\:Net:80:WPA2") == ["*", "My:Net", "80", "WPA2"]
    assert W.split_terse(r"a\\b:c") == ["a\\b", "c"]


@pytest.mark.parametrize("sec,kind", [("WPA2", "psk"), ("WPA1 WPA2", "psk"), ("WPA2 WPA3", "psk"), ("WPA3", "sae"),
                                      ("", "open"), ("WPA2 802.1X", "enterprise"), ("WEP", "wep")])
def test_security_kinds(sec, kind):
    assert W.security_kind(sec) == kind


def test_scan_groups_by_name_and_puts_the_network_in_use_first():
    text = "\n".join([
        " :Neighbour:90:WPA2:6:2437 MHz",
        "*:Home:60:WPA2:36:5180 MHz",
        " :Home:75:WPA2:1:2412 MHz",
        " ::50:WPA2:1:2412 MHz",                 # hidden network: no name
        " :PrintFarm-Setup:99:WPA2:6:2437 MHz",  # our own setup Wi-Fi
        " :Cafe:20::11:2462 MHz",
    ])
    nets = W.parse_scan(text, ("PrintFarm-Setup",))
    assert [n["ssid"] for n in nets] == ["Home", "Neighbour", "Cafe"]
    assert nets[0]["in_use"] and nets[0]["band"] == "5 GHz" and set(nets[0]["bands"]) == {"2.4 GHz", "5 GHz"}
    assert nets[2]["security"] == "open"
    assert W.bars(80) == 4 and W.bars(40) == 2 and W.bars(0) == 0


def test_client_keyfile_is_safe_for_any_name_and_password():
    text = W.client_keyfile("Caf;é 1", " pass\\word", "psk", hidden=True)
    assert "ssid=67;97;102;59;195;169;32;49;" in text         # bytes: ';' and non-ASCII can't break the file
    assert "psk=\\spass\\\\word" in text                       # leading space and backslash escaped
    assert "hidden=true" in text and "key-mgmt=wpa-psk" in text
    assert "[wifi-security]" not in W.client_keyfile("Open", "", "open", hidden=False)
    assert "key-mgmt=sae" in W.client_keyfile("New", "12345678", "sae", hidden=False)


def test_passwords_and_names_are_checked():
    assert W.check_password("12345678", "psk") == "12345678"
    assert W.check_password("ignored", "open") == ""
    for bad in ("short", "x" * 64, "æøå12345"):
        with pytest.raises(W.Fail):
            W.check_password(bad, "psk")
    assert W.check_password("0123456789abcdef" * 4, "psk")    # 64 hex digits = a raw key
    with pytest.raises(W.Fail) as e:
        W.check_password("12345678", "enterprise")
    assert e.value.code == "unsupported_security"
    for bad in ("", "x" * 33, "a\nb"):
        with pytest.raises(W.Fail):
            W.check_ssid(bad)


def test_nmcli_errors_are_explained():
    assert W.error_from_nmcli("Error: Connection activation failed: Secrets were required, but not provided") == "wrong_password"
    assert W.error_from_nmcli("Error: No network with SSID 'x' found.") == "not_found"
    assert W.error_from_nmcli("something else") == "connect_failed"


def test_hotspot_is_wpa2_on_its_own_address():
    text = W.hotspot_keyfile("wlan0")
    assert "mode=ap" in text and f"ssid={W.HOTSPOT_SSID}" in text and f"psk={W.HOTSPOT_PASSWORD}" in text
    assert f"address1={W.HOTSPOT_ADDRESS}/24" in text and "method=shared" in text and "autoconnect=false" in text


# ------------------------------------------------------------------ /api/wifi with a fake helper
@pytest.fixture()
def client(tmp_path, monkeypatch):
    state = tmp_path / "fake-wifi.json"
    monkeypatch.setenv("PRINTFARM_WIFI_HELPER", str(FAKE))
    monkeypatch.setenv("PRINTFARM_WIFI_FAKE", str(state))
    monkeypatch.delenv("PRINTFARM_INSTALL", raising=False)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.machine = lambda: json.loads(state.read_text()) if state.exists() else {}

        def setm(**kw):
            m = c.machine()
            m.update(kw)
            state.write_text(json.dumps(m))
        c.setm = setm
        c.data = tmp_path
        yield c


def wait_joined(client, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        st = client.get("/api/wifi").json()
        if not st["joining"]:
            return st
        time.sleep(0.1)
    raise AssertionError("still joining")


def test_status_scan_and_join(client):
    st = client.get("/api/wifi").json()
    assert st["supported"] and st["status"]["wifi"]["ssid"] == "Hjemme-WiFi" and not st["via_wifi"]
    nets = client.post("/api/wifi/scan").json()["networks"]
    assert nets[0]["ssid"] == "Hjemme-WiFi" and nets[0]["in_use"]
    r = client.post("/api/wifi/connect", json={"ssid": "Naboens net", "password": "forkert123", "security": "psk"})
    assert r.status_code == 202
    st = wait_joined(client)
    assert st["last"]["error"] == "wrong_password" and "password looks wrong" in st["last_text"]
    client.post("/api/wifi/connect", json={"ssid": "Naboens net", "password": "hemmelig123", "security": "psk"})
    st = wait_joined(client)
    assert st["status"]["wifi"]["ssid"] == "Naboens net" and st["last_text"] == ""
    assert any(n["ssid"] == "Naboens net" for n in st["status"]["saved"])


def test_danish_error_text(client):
    client.post("/api/wifi/connect", json={"ssid": "Firma-Corp", "password": "x" * 8})
    wait_joined(client)
    st = client.get("/api/wifi", headers={"X-Lang": "da"}).json()
    assert "firma-login" in st["last_text"]


def test_forget_country_hotspot_and_auto(client):
    uuid = client.get("/api/wifi").json()["status"]["saved"][0]["uuid"]
    assert client.post("/api/wifi/forget", json={"uuid": uuid}).json()["saved"] == []
    client.setm(blocked=True, country="")
    assert client.post("/api/wifi/country", json={"country": "dk"}).json()["country"] == "DK"
    assert client.post("/api/wifi/hotspot", json={"on": True}).json()["hotspot"]["active"]
    assert client.get("/api/wifi").json()["status"]["wifi"]["mode"] == "hotspot"
    assert client.post("/api/wifi/hotspot", json={"on": False}).json()["hotspot"]["active"] is False
    assert client.put("/api/wifi/auto", json={"hotspot": False}).json()["hotspot"]["auto"] is False


def test_not_available_without_the_helper(client, monkeypatch):
    monkeypatch.delenv("PRINTFARM_WIFI_HELPER")
    from app.wifi import routes
    monkeypatch.setattr(routes, "INSTALLED", Path("/nonexistent/a"))
    monkeypatch.setattr(routes, "PACKAGED", Path("/nonexistent/b"))
    st = client.get("/api/wifi").json()
    assert not st["supported"] and st["reason"] == "no_helper"


# ------------------------------------------------------------------ the local admin key (for the menu)
def test_local_admin_key_from_this_computer_only(tmp_path):
    app = create_app(tmp_path)
    key = (tmp_path / ".local-admin").read_text()
    assert len(key) > 30 and oct((tmp_path / ".local-admin").stat().st_mode & 0o777) == "0o600"
    local = {"X-PrintFarm-Local": key}
    with TestClient(app, client=("127.0.0.1", 40000)) as c:
        assert c.post("/api/auth/password", json={"new": "rigtig-kode-1"}).status_code == 200
        c.cookies.clear()
        assert c.get("/api/printers").status_code == 401                   # login is on now
        assert c.get("/api/printers", headers=local).status_code == 200     # the menu on this computer
        assert c.get("/api/printers", headers={"X-PrintFarm-Local": "wrong"}).status_code == 401
        # through a proxy on this computer (tailscale serve, public link): not the menu
        assert c.get("/api/printers", headers={**local, "X-Forwarded-For": "1.2.3.4"}).status_code == 401
        # forgot the password: the menu sets a new one without the old one, and other devices log out
        assert c.post("/api/auth/password", json={"new": "ny-kode-1234"}, headers=local).status_code == 200
        assert c.post("/api/auth/login", json={"password": "ny-kode-1234"}).status_code == 200
        c.cookies.clear()
        assert c.post("/api/auth/password/remove", json={"current": ""}, headers=local).status_code == 200
        assert c.get("/api/auth/status").json()["enabled"] is False
    with TestClient(app, client=("192.168.1.20", 40000)) as c:
        c.post("/api/auth/password", json={"new": "rigtig-kode-1"})
        c.cookies.clear()
        assert c.get("/api/printers", headers=local).status_code == 401     # the same key from another device


# ------------------------------------------------------------------ the menu's pure parts
def test_menu_texts_all_have_danish():
    tree = ast.parse((ROOT / "packaging" / "setup" / "printfarm-setup").read_text())
    used = {n.args[0].value for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "T"
            and n.args and isinstance(n.args[0], ast.Constant)}
    used.add(M.OWN_NAME)
    missing = sorted(u for u in used if u not in M.DA)
    assert not missing, missing
    for en, da in M.DA.items():
        assert set(__import__("re").findall(r"{\w+}", en)) == set(__import__("re").findall(r"{\w+}", da)), en
    M.LANG[0] = "da"
    assert M.T("Connected to {ssid}", ssid="X") == "Forbundet til X"
    M.LANG[0] = "en"


def test_menu_qr_code_matches_the_browser_one():
    m = M.qr_matrix("http://printfarm.local")
    assert len(m) == 25
    # finder patterns in three corners, timing pattern between them
    for x0, y0 in ((0, 0), (18, 0), (0, 18)):
        assert all(m[y0][x0 + i] for i in range(7)) and not m[y0 + 1][x0 + 1]
    assert [m[6][x] for x in range(8, 17)] == [i % 2 == 0 for i in range(8, 17)]
    lines = M.qr_lines("http://printfarm.local")
    assert len(lines) == (25 + 4 + 1) // 2 and all(len(line) == 29 for line in lines)


def test_menu_finds_the_install_from_systemd(monkeypatch, tmp_path):
    (tmp_path / ".port").write_text("8080")
    text = ("LoadState=loaded\nWorkingDirectory=/opt/printfarm\nExecStart={ path=/opt/printfarm/.venv/bin/python ; "
            f"argv[]=/opt/printfarm/.venv/bin/python run.py --data {tmp_path} --port 80 --fallback-port 8080 ; ignore_errors=no }}\n")
    monkeypatch.setattr(M, "run", lambda *a, **k: (0, text))
    monkeypatch.delenv("PRINTFARM_SETUP_DATA", raising=False)
    monkeypatch.delenv("PRINTFARM_SETUP_URL", raising=False)
    inst = M.find_install()
    assert inst["dir"] == "/opt/printfarm" and inst["data"] == str(tmp_path) and inst["port"] == 8080
    assert inst["url"] == "http://127.0.0.1:8080"
    assert M.ssh_server_ip("192.168.1.10 50000 192.168.1.42 22") == "192.168.1.42"


# ------------------------------------------------------------------ the real helper against a fake nmcli
@pytest.fixture()
def machine(tmp_path, monkeypatch):
    import os
    nm = tmp_path / "nm.json"
    monkeypatch.setenv("FAKE_NM", str(nm))
    monkeypatch.setenv("PATH", f"{Path(__file__).parent / 'fake_wifi' / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setattr(W, "CONN_DIR", str(tmp_path / "system-connections"))
    monkeypatch.setattr(W, "RUN_DIR", str(tmp_path / "run"))
    monkeypatch.setattr(W, "CONF", str(tmp_path / "wifi.json"))
    monkeypatch.setattr(W, "blocked", lambda: False)
    monkeypatch.setattr(W, "addrs", lambda iface: ["192.168.1.42/24"] if iface == "wlan0" else [])
    monkeypatch.setattr(W.time, "sleep", lambda s: None)
    return lambda: json.loads(nm.read_text())


def test_helper_status_scan_and_join(machine):
    st = W.status()
    assert st["wifi"]["ssid"] == "Home" and st["wifi"]["mode"] == "client" and st["saved"][0]["ssid"] == "Home"
    nets = W.scan()["networks"]
    assert [n["ssid"] for n in nets] == ["Home", "Work:Lab", "Cafe"]
    with pytest.raises(W.Fail) as e:
        W.connect({"ssid": "Work:Lab", "password": "forkert123"})
    assert e.value.code == "wrong_password"
    m = machine()
    assert m["active"] == "Home" and len(m["conns"]) == 1          # the failed network is gone, the old one is back
    assert W.last_result()["error"] == "wrong_password"
    W.connect({"ssid": "Work:Lab", "password": "hemmelig123"})
    m = machine()
    assert m["active"] == "Work:Lab"
    new = next(c for c in m["conns"] if c["ssid"] == "Work:Lab")
    assert oct(Path(new["file"]).stat().st_mode & 0o777) == "0o600" and new["psk"] == "hemmelig123"
    W.forget({"uuid": "11111111-1111-1111-1111-111111111111"})
    assert [c["ssid"] for c in machine()["conns"]] == ["Work:Lab"]
    with pytest.raises(W.Fail):
        W.forget({"uuid": "; rm -rf /"})
