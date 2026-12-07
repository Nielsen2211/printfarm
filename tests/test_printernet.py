"""Printer network (Raspberry Pi Wi-Fi for the printers): the root helper's pure parts, and the API end to end with a
fake helper (tests/fake_printernet)."""
import importlib.machinery
import importlib.util
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import discovery
from app.auth import remote
from app.main import create_app
from app.printernet import service as pn_service

ROOT = Path(__file__).resolve().parent.parent
FAKE = Path(__file__).parent / "fake_printernet" / "printfarm-printernet"


def load_helper():
    path = ROOT / "packaging" / "printernet" / "printfarm-printernet"
    loader = importlib.machinery.SourceFileLoader("printernet_helper", str(path))
    spec = importlib.util.spec_from_loader("printernet_helper", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


H = load_helper()


# ------------------------------------------------------------------ the root helper (pure parts)
def test_helper_checks_every_value():
    ok = H.check_settings({"ssid": "PrintFarm-Printers", "password": "nozzle-spool-4821", "country": "dk", "channel": 6})
    assert ok == {"ssid": "PrintFarm-Printers", "password": "nozzle-spool-4821", "country": "DK", "channel": 6, "internet": False}
    for bad in ({"ssid": "", "password": "x" * 10}, {"ssid": "a\nb", "password": "x" * 10},
                {"ssid": "x" * 33, "password": "x" * 10}, {"ssid": "Bad;name", "password": "x" * 10},
                {"ssid": "Printers", "password": "short"}, {"ssid": "Printers", "password": "x" * 64},
                {"ssid": "Printers", "password": " leading-space"}, {"ssid": "Printers", "password": "back\\slash1"},
                {"ssid": "Printers", "password": "line\nbreak12"},
                {"ssid": "Printers", "password": "x" * 10, "country": "DNK"},
                {"ssid": "Printers", "password": "x" * 10, "channel": 13}):
        with pytest.raises(H.Fail):
            H.check_settings(bad)


def test_helper_subnet_avoids_the_company_network():
    assert str(H.pick_subnet(["192.168.1.50/24"])) == "10.42.0.0/24"
    assert str(H.pick_subnet(["10.42.0.7/16"])) == "10.43.0.0/24"
    assert str(H.pick_subnet(["10.0.0.5/8"])) == "172.31.42.0/24"


def test_helper_access_point_settings():
    cfg = H.check_settings({"ssid": "Printers", "password": "nozzle-spool-4821", "channel": 0})
    import ipaddress
    text = H.keyfile(cfg, "wlan0", ipaddress.ip_network("10.42.0.0/24"))
    assert "mode=ap" in text and "ssid=Printers" in text and "psk=nozzle-spool-4821" in text
    assert "method=shared" in text and "address1=10.42.0.1/24" in text and "pmf=1" in text and "proto=rsn" in text
    assert "channel=" not in text   # automatic
    assert "[ipv6]\nmethod=disabled" in text


def test_helper_firewall_keeps_printers_away_from_the_company_network():
    closed = H.ruleset("wlan0", internet=False)
    assert 'oifname "wlan0" ct state established,related accept' in closed
    assert 'oifname "wlan0" drop' in closed          # nobody on the company network reaches a printer
    assert 'iifname "wlan0" drop' in closed          # printers reach nothing beyond the Pi
    opened = H.ruleset("wlan0", internet=True)
    assert 'iifname "wlan0" drop' not in opened
    assert "192.168.0.0/16" in opened and "10.0.0.0/8" in opened and "100.64.0.0/10" in opened  # internet only
    assert "priority -10" in opened


def test_helper_reads_who_is_connected():
    leases = H.parse_leases("1765000000 AA:BB:CC:DD:EE:01 10.42.0.23 X1C-garage *\n1765000000 aa:bb:cc:dd:ee:02 10.42.0.24 * 01:aa\n")
    assert leases["aa:bb:cc:dd:ee:01"] == {"ip": "10.42.0.23", "hostname": "X1C-garage", "expires": 1765000000}
    assert leases["aa:bb:cc:dd:ee:02"]["hostname"] == ""
    dump = ("Station aa:bb:cc:dd:ee:01 (on wlan0)\n\tinactive time:\t120 ms\n\tsignal:  \t-52 [-52, -54] dBm\n"
            "\tconnected time:\t3605 seconds\nStation aa:bb:cc:dd:ee:03 (on wlan0)\n\tsignal:  \t-71 dBm\n")
    st = H.parse_stations(dump)
    assert st["aa:bb:cc:dd:ee:01"] == {"signal": -52, "connected_s": 3605}
    assert st["aa:bb:cc:dd:ee:03"]["signal"] == -71
    neigh = H.parse_neigh("10.42.0.30 lladdr aa:bb:cc:dd:ee:03 REACHABLE\n10.42.0.31 FAILED\n")
    assert neigh == {"aa:bb:cc:dd:ee:03": "10.42.0.30"}


def test_helper_reads_the_wifi_name():
    assert H.parse_iw_link("Connected to aa:bb:cc:dd:ee:ff (on wlan0)\n\tSSID: Firma WiFi\n\tfreq: 2412\n") == "Firma WiFi"
    assert H.parse_iw_link("Not connected.\n") == ""


def test_discovery_searches_every_network_the_pi_is_on():
    data = [{"ifname": "lo", "flags": ["LOOPBACK", "UP"], "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
            {"ifname": "eth0", "flags": ["UP"], "addr_info": [{"family": "inet", "local": "192.168.18.23", "prefixlen": 24}]},
            {"ifname": "wlan0", "flags": ["UP"], "addr_info": [{"family": "inet", "local": "10.20.5.33", "prefixlen": 16}]},
            {"ifname": "docker0", "flags": ["UP"], "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16}]},
            {"ifname": "tailscale0", "flags": ["UP"], "addr_info": [{"family": "inet", "local": "100.101.1.2", "prefixlen": 32}]},
            {"ifname": "eth1", "flags": [], "addr_info": [{"family": "inet", "local": "192.168.99.2", "prefixlen": 24}]}]
    got = {ip: str(n) for ip, n in discovery.parse_ip_addr(data)}
    # the printers' router on the cable, and the office Wi-Fi cut down to the /24 around us
    assert got == {"192.168.18.23": "192.168.18.0/24", "10.20.5.33": "10.20.5.0/24"}


# ------------------------------------------------------------------ the API with a fake helper
@pytest.fixture()
def client(tmp_path, monkeypatch):
    state = tmp_path / "fake-machine.json"
    monkeypatch.setenv("PRINTFARM_PRINTERNET_HELPER", str(FAKE))
    monkeypatch.setenv("PRINTERNET_FAKE", str(state))
    monkeypatch.delenv("PRINTFARM_INSTALL", raising=False)
    monkeypatch.setattr(pn_service, "LOOP_S", 3600)
    monkeypatch.setattr(pn_service, "AUTO_S", 3600)

    async def no_scan(self, force=False):
        return list(self.items.values())
    monkeypatch.setattr(discovery.DiscoveryCache, "refresh", no_scan)

    async def no_loop(self):   # tests call auto_check() themselves
        return None
    monkeypatch.setattr(pn_service.PrinterNet, "_auto_loop", no_loop)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.app_ = app
        c.machine = lambda: json.loads(state.read_text()) if state.exists() else {}

        def setm(**kw):
            m = c.machine()
            m.update(kw)
            state.write_text(json.dumps(m))
        c.setm = setm
        yield c
    remote.HIDDEN_NETWORKS.clear()


def test_off_by_default_with_a_ready_suggestion(client):
    st = client.get("/api/printernet").json()
    assert st["supported"] and not st["on"] and not st["enabled"]
    assert st["settings"]["ssid"] == "PrintFarm-Printers"
    assert len(st["settings"]["password"]) >= 8 and st["settings"]["country"] == "DK"
    assert st["checks"] == {"cable": True, "internet_on_cable": True, "via_cable": True, "uplink_ok": True}
    assert st["capacity"] == 8
    assert client.get("/api/gettingstarted").json()["printer_network"] == {"available": True, "on": False}


def test_turn_on_confirm_and_off(client):
    st = client.post("/api/printernet/on", json={"ssid": "Printers", "password": "nozzle-spool-4821", "country": "DK"}).json()
    assert st["on"] and st["confirm_in"] > 100 and not st["enabled"]
    assert st["address"] == "10.42.0.1" and st["subnet"] == "10.42.0.0/24"
    m = client.machine()
    assert m["ap"] and m["ssid"] == "Printers" and m["internet"] is False
    # discovery also searches the printer network; its address is kept out of QR codes and printfarm.local
    assert "10.42.0.0/24" in [str(n) for n in discovery.extra_networks()]
    assert remote.HIDDEN_NETWORKS == {"10.42.0.0/24"}
    st = client.post("/api/printernet/confirm").json()
    assert st["enabled"] and st["confirm_in"] == 0
    # the password is kept encrypted, but shown to the owner (to type it on the printers)
    row = client.app_.state.db.one("SELECT value FROM settings WHERE key = 'printernet.password'")
    assert "nozzle" not in row["value"]
    assert st["settings"]["password"] == "nozzle-spool-4821"
    st = client.put("/api/printernet/internet", json={"internet": True}).json()
    assert st["settings"]["internet"] and client.machine()["internet"] is True
    st = client.post("/api/printernet/off").json()
    assert not st["on"] and not st["enabled"] and not client.machine()["ap"]
    assert remote.HIDDEN_NETWORKS == set()
    assert discovery.extra_networks() == []


def test_turns_itself_off_when_the_browser_cannot_reach_it(client, monkeypatch):
    monkeypatch.setattr(pn_service, "CONFIRM_S", 0.5)
    assert client.post("/api/printernet/on", json={}).status_code == 200
    end = time.time() + 10
    while time.time() < end and client.machine()["ap"]:
        time.sleep(0.1)
    st = client.get("/api/printernet").json()
    assert not st["on"] and not st["enabled"]
    assert "turned the printer network off again" in st["error"]
    assert client.post("/api/printernet/dismiss").json()["error"] == ""


def test_needs_a_cable_and_a_browser_on_the_cable(client):
    client.get("/api/printernet")
    client.setm(cable=False)
    r = client.post("/api/printernet/on", json={})
    assert r.status_code == 409 and "network cable" in r.json()["detail"]
    client.setm(cable=True, wifi_ips=["testserver/24"])   # TestClient talks to "testserver": as if over the Wi-Fi
    r = client.post("/api/printernet/on", json={})
    assert r.status_code == 409 and "over this computer's Wi-Fi" in r.json()["detail"]
    client.setm(wifi_ips=["192.168.1.60/24"], default_iface="wlan0")
    r = client.post("/api/printernet/on", json={})
    assert r.status_code == 409 and "internet over Wi-Fi" in r.json()["detail"]
    assert not client.machine()["ap"]
    r = client.post("/api/printernet/on", json={}, headers={"X-Lang": "da"})
    assert "wifi" in r.json()["detail"]


def test_a_failed_start_says_why(client):
    client.setm(fail_up=True)
    r = client.post("/api/printernet/on", json={})
    assert r.status_code == 409 and "no secrets" in r.json()["detail"]
    assert not client.get("/api/printernet").json()["on"]


def test_printers_that_move_over_are_followed(client):
    c = client
    pid = c.post("/api/printers", json={"name": "Bambu i garagen", "kind": "simulator", "config": {"host": "192.168.1.77"}}).json()["id"]
    c.app_.state.printernet.arp = lambda: {"192.168.1.77": "aa:bb:cc:dd:ee:01"}
    c.post("/api/printernet/on", json={})
    c.post("/api/printernet/confirm")
    c.setm(clients=[{"mac": "aa:bb:cc:dd:ee:01", "ip": "10.42.0.23", "hostname": "", "signal": -50, "connected_s": 30},
                    {"mac": "aa:bb:cc:dd:ee:09", "ip": "10.42.0.40", "hostname": "phone", "signal": -60, "connected_s": 5}])
    st = c.post("/api/printernet/refresh").json()
    assert c.app_.state.db.get_printer(pid)["config"]["host"] == "10.42.0.23"
    assert st["moved"][0]["name"] == "Bambu i garagen" and st["moved"][0]["new"] == "10.42.0.23"
    by_ip = {x["ip"]: x for x in st["clients"]}
    assert by_ip["10.42.0.23"]["printer_name"] == "Bambu i garagen"
    assert by_ip["10.42.0.40"]["printer_id"] is None


def test_not_offered_in_docker(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINTFARM_PRINTERNET_HELPER", str(FAKE))
    monkeypatch.setenv("PRINTERNET_FAKE", str(tmp_path / "m.json"))
    monkeypatch.setenv("PRINTFARM_INSTALL", "docker")
    with TestClient(create_app(tmp_path)) as c:
        st = c.get("/api/printernet").json()
        assert not st["supported"] and st["reason"] == "docker" and "Docker" in st["reason_text"]
        assert c.post("/api/printernet/on", json={}).status_code == 409


def test_without_the_helper_it_says_what_to_run(tmp_path, monkeypatch):
    monkeypatch.delenv("PRINTFARM_PRINTERNET_HELPER", raising=False)
    monkeypatch.delenv("PRINTFARM_INSTALL", raising=False)
    monkeypatch.setattr("app.printernet.helper.INSTALLED", tmp_path / "missing")
    monkeypatch.setattr("app.printernet.helper.PACKAGED", tmp_path / "missing2")
    with TestClient(create_app(tmp_path)) as c:
        st = c.get("/api/printernet").json()
        assert not st["supported"] and st["reason"] == "no_helper" and "install.sh" in st["reason_text"]


# ------------------------------------------------------------------ printers on their own router behind the cable
def rasmus_setup(c):
    """Pi 4: Wi-Fi on the office network (internet), cable to a separate router (no internet, no WAN) with the printers.
    NetworkManager prefers the cable, so the Pi's internet goes to the dead router."""
    c.setm(eth_ips=["192.168.18.23/24"], eth_gw="192.168.18.1", eth_internet=False, wifi_ips=["10.20.5.33/24"],
           wifi_gw="10.20.5.1", wifi_internet=True, wifi_ssid="Firma-WiFi")


def test_printers_router_is_recognised_and_fixed_by_itself(client):
    c = client
    rasmus_setup(c)
    pid = c.post("/api/printers", json={"name": "P1S hylde", "kind": "simulator", "config": {"host": "192.168.18.40"}}).json()["id"]
    st = c.post("/api/printernet/refresh").json()
    assert st["supported"] and st["mode"] == "" and st["suggested"] == "router"
    cable, wifi = st["links"]["cable"], st["links"]["wifi"]
    assert cable["connected"] and cable["ip"] == "192.168.18.23" and cable["gateway"] == "192.168.18.1"
    assert cable["internet"] is False and cable["default"] is True and cable["printers"] == ["P1S hylde"]
    assert wifi["name"] == "Firma-WiFi" and wifi["internet"] is True and wifi["role"] == "network"
    assert st["internet_via"] == ""     # the default route goes to a router without internet
    assert st["router"]["checks"] == {"cable": True, "wifi": True, "wifi_internet": True, "cable_internet": False}

    svc = c.app_.state.printernet
    c.portal.call(svc.auto_check)       # seen once: wait for a second look
    assert not c.machine()["router"]
    c.portal.call(svc.auto_check)
    assert c.machine()["router"]
    st = c.get("/api/printernet").json()
    assert st["mode"] == "router" and st["notice"] == "auto_router" and st["internet_via"] == "wifi"
    assert st["links"]["cable"]["role"] == "printers" and st["links"]["cable"]["gateway"] == "192.168.18.1"
    assert st["router"]["active"] and st["router"]["gateway"] == "192.168.18.1"
    # PrintFarm searches the printers' router network, and keeps its address out of QR codes and printfarm.local
    assert "192.168.18.0/24" in [str(n) for n in discovery.extra_networks()]
    assert remote.HIDDEN_NETWORKS == {"192.168.18.0/24"}
    assert c.get("/api/gettingstarted").json()["printer_network"]["on"] is True
    assert c.app_.state.db.get_printer(pid)["config"]["host"] == "192.168.18.40"

    # the Pi's Wi-Fi can't become the printers' Wi-Fi at the same time
    r = c.post("/api/printernet/on", json={})
    assert r.status_code == 409

    # the owner stops it: the cable may carry internet again, and we never turn it on by ourselves again
    st = c.post("/api/printernet/router", json={"on": False}).json()
    assert st["mode"] == "" and not c.machine()["router"] and remote.HIDDEN_NETWORKS == set()
    c.portal.call(svc.auto_check)
    c.portal.call(svc.auto_check)
    assert not c.machine()["router"]
    st = c.post("/api/printernet/router", json={"on": True}).json()
    assert st["mode"] == "router" and st["notice"] == ""


def test_printers_router_needs_the_wifi_on_the_normal_network(client):
    c = client
    rasmus_setup(c)
    c.setm(wifi_connected=False)
    st = c.post("/api/printernet/refresh").json()
    assert st["router"]["checks"]["wifi"] is False and st["suggested"] == "ap"
    r = c.post("/api/printernet/router", json={"on": True}, headers={"X-Lang": "da"})
    assert r.status_code == 409 and "normale netværk" in r.json()["detail"]
    c.portal.call(c.app_.state.printernet.auto_check)
    c.portal.call(c.app_.state.printernet.auto_check)
    assert not c.machine()["router"]


def test_a_cable_with_internet_is_left_alone(client):
    c = client
    st = c.get("/api/printernet").json()
    assert st["suggested"] == "ap" and st["internet_via"] == "cable"
    for _ in range(3):
        c.portal.call(c.app_.state.printernet.auto_check)
    assert not c.machine()["router"]
