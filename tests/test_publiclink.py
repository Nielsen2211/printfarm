"""Public link: Tailscale Funnel and Cloudflare Tunnel, driven end to end with fake programs (tests/fake_tunnel)."""
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.routes import cross_site
from app.main import create_app
from app.publiclink import parse
from app.publiclink import service as pl_service

FAKE = Path(__file__).parent / "fake_tunnel"
PW = "korrekt hest batteri"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PRINTFARM_PUBLICLINK_BIN", str(FAKE))

    async def online(host, port=443, timeout=8):
        return True
    monkeypatch.setattr(pl_service, "reachable", online)
    monkeypatch.setattr(pl_service, "SYSTEM_SOCK", str(tmp_path / "no-system-tailscale" / "tailscaled.sock"))
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.data = tmp_path
        yield c


def login_on(c):
    assert c.post("/api/auth/password", json={"new": PW}).status_code == 200


def wait(c, cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        st = c.get("/api/publiclink").json()
        if cond(st):
            return st
        time.sleep(0.2)
    raise AssertionError(f"timed out, last state: {st}")


def ts(c, name):
    return c.data / ".publiclink" / "tailscale" / name


# ------------------------------------------------------------------ pure helpers
def test_parse_helpers():
    assert parse.arch("aarch64") == "arm64"
    assert parse.arch("armv7l") == "arm"
    assert parse.arch("x86_64") == "amd64"
    assert parse.arch("x86_64", "Windows") is None
    assert parse.clean_hostname("https://Print.Firma.dk/abc") == "print.firma.dk"
    assert parse.clean_hostname("not a host") == ""
    assert parse.first(parse.TRYCF, "INF |  https://a-b-c.trycloudflare.com  |") == "https://a-b-c.trycloudflare.com"
    st = {"Web": {"pf.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8080"}}}}, "AllowFunnel": {"pf.ts.net:443": True}}
    assert parse.funnel_url(st, 8080) == "https://pf.ts.net"
    assert parse.funnel_url(st, 9000) == ""
    assert parse.funnel_url({**st, "AllowFunnel": {}}, 8080) == ""  # serve only (private) is not public


def test_cross_site_accepts_the_public_link():
    h = {"host": "127.0.0.1:8080", "origin": "https://printfarm.tail1234.ts.net"}
    assert cross_site(h)
    assert not cross_site(h, {"printfarm.tail1234.ts.net"})


# ------------------------------------------------------------------ login is required
def test_needs_login(client):
    st = client.get("/api/publiclink").json()
    assert st["phase"] == "off" and st["auth"] is False and st["installed"]["tailscale"]
    r = client.post("/api/publiclink/start", json={"provider": "tailscale"})
    assert r.status_code == 409
    assert "login" in r.json()["detail"].lower()


# ------------------------------------------------------------------ Tailscale Funnel
def test_tailscale_funnel_login_approve_and_off(client):
    login_on(client)
    ts(client, "x").parent.mkdir(parents=True, exist_ok=True)
    ts(client, "need-approve").write_text("1")
    assert client.post("/api/publiclink/start", json={"provider": "tailscale"}).status_code == 200
    st = wait(client, lambda s: s["phase"] == "login")
    assert st["login_url"] == "https://login.tailscale.com/a/abc123"
    ts(client, "loggedin").write_text("1")
    st = wait(client, lambda s: s["phase"] == "approve")
    assert st["approve_url"].startswith("https://login.tailscale.com/f/funnel")
    ts(client, "approved").write_text("1")
    st = wait(client, lambda s: s["phase"] == "on")
    assert st["url"] == "https://printfarm.tail1234.ts.net"
    assert st["provider"] == "tailscale"
    assert ts(client, "funnel").read_text() == "8080"

    # the public page may make changes (its proxy can rewrite Host)
    r = client.post("/api/auth/logout", headers={"origin": "https://printfarm.tail1234.ts.net", "host": "127.0.0.1:8080"})
    assert r.status_code != 403

    # turning login off takes PrintFarm off the internet
    assert client.post("/api/auth/login", json={"password": PW}).status_code == 200
    assert client.post("/api/auth/password/remove", json={"current": PW}).status_code == 200
    st = client.get("/api/publiclink").json()
    assert st["phase"] == "off" and st["provider"] == ""
    assert not ts(client, "funnel").exists()  # funnel reset
    assert not ts(client, "daemon").exists()  # tailscaled stopped


def test_tailscale_comes_back_after_restart(client, tmp_path, monkeypatch):
    login_on(client)
    ts(client, "x").parent.mkdir(parents=True, exist_ok=True)
    ts(client, "loggedin").write_text("1")
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    wait(client, lambda s: s["phase"] == "on")
    client.__exit__(None, None, None)  # shut down PrintFarm
    with TestClient(create_app(tmp_path)) as c2:
        c2.data = tmp_path
        c2.cookies.update(client.cookies)
        st = wait(c2, lambda s: s["phase"] == "on")
        assert st["url"] == "https://printfarm.tail1234.ts.net"


# ------------------------------------------------------------------ Cloudflare
def test_cloudflare_quick_link_changes_on_restart(client):
    login_on(client)
    assert client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "quick"}).status_code == 200
    st = wait(client, lambda s: s["phase"] == "on")
    assert st["url"] == "https://quick-1.trycloudflare.com"
    # a new link is announced and phone notifications follow it
    assert client.app.state.notify.prefs.get("app_url") == ""
    svc = client.app.state.publiclink
    client.portal.call(svc.cfd.proc.stop)  # cloudflared stops; the daemon starts it again
    st = wait(client, lambda s: s["phase"] == "on" and s["url"].endswith("quick-2.trycloudflare.com"))
    assert client.app.state.notify.prefs.get("app_url") == "https://quick-2.trycloudflare.com"
    assert client.post("/api/publiclink/stop").json()["phase"] == "off"


def test_cloudflare_own_domain(client):
    login_on(client)
    bad = client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "domain", "hostname": "nope"})
    assert bad.status_code == 409
    r = client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "domain", "hostname": "https://Print.Firma.dk/"})
    assert r.status_code == 200
    st = wait(client, lambda s: s["phase"] == "login")
    assert st["login_url"].startswith("https://dash.cloudflare.com/argotunnel")
    home = client.data / ".publiclink" / "cloudflare"
    (home / "go").write_text("1")
    st = wait(client, lambda s: s["phase"] == "on")
    assert st["url"] == "https://print.firma.dk"
    assert (home / "routed").read_text() == "print.firma.dk"
    cfg = (home / "config.yml").read_text()
    assert "hostname: print.firma.dk" in cfg and "service: http://127.0.0.1:8080" in cfg
    assert st["cloudflare"]["logged_in"]


def test_cloudflare_domain_not_on_account(client):
    login_on(client)
    home = client.data / ".publiclink" / "cloudflare"
    (home / "go").parent.mkdir(parents=True, exist_ok=True)
    (home / "go").write_text("1")
    client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "domain", "hostname": "print.firma.invalid"})
    st = wait(client, lambda s: s["phase"] == "error")
    assert "print.firma.invalid" in st["error"] and "zone not found" in st["detail"]


def test_cloudflare_token(client):
    login_on(client)
    client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "token", "hostname": "print.firma.dk", "token": "bad"})
    st = wait(client, lambda s: s["phase"] == "error")
    assert "token" in st["error"]
    client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "token", "hostname": "print.firma.dk", "token": "good-token"})
    st = wait(client, lambda s: s["phase"] == "on")
    assert st["url"] == "https://print.firma.dk" and st["cloudflare"]["has_token"]
    # the token is stored encrypted and never sent back
    row = client.app.state.db.one("SELECT value FROM settings WHERE key = 'publiclink.cf_token'")
    assert "good-token" not in row["value"]
    assert "good-token" not in client.get("/api/publiclink").text


def test_reset_password_keeps_it_off_after_restart(client, tmp_path):
    login_on(client)
    client.post("/api/publiclink/start", json={"provider": "cloudflare", "mode": "quick"})
    wait(client, lambda s: s["phase"] == "on")
    client.__exit__(None, None, None)
    client.app.state.auth.remove_password(PW)  # what run.py --reset-password does
    with TestClient(create_app(tmp_path)) as c2:
        st = c2.get("/api/publiclink").json()
        assert st["phase"] == "off" and st["provider"] == ""


# ------------------------------------------------------------------ when it can't work, it says why
def test_no_internet_is_said_plainly(client, monkeypatch):
    login_on(client)

    async def offline(host, port=443, timeout=8):
        return False
    monkeypatch.setattr(pl_service, "reachable", offline)
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    st = wait(client, lambda s: s["phase"] == "error")
    assert "no internet" in st["error"] and "controlplane.tailscale.com" in st["error"]
    # the Pi's internet went to a printers' router without internet: say that, and where to fix it
    pn = client.app.state.printernet
    monkeypatch.setattr(pn, "needs_router_fix", lambda st: True)
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    st = wait(client, lambda s: s["phase"] == "error" and "printers' router" in s["error"])
    assert "Printer network" in st["error"]


def test_tailscale_that_cannot_reach_its_servers_says_so(client, monkeypatch):
    monkeypatch.setattr(pl_service, "TS_NO_URL_S", 1)
    login_on(client)
    ts(client, "x").parent.mkdir(parents=True, exist_ok=True)
    ts(client, "offline").write_text("1")
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    st = wait(client, lambda s: s["phase"] == "error")
    assert "could not reach its servers" in st["error"]


def test_uses_the_tailscale_already_on_the_computer(client, tmp_path, monkeypatch):
    sysdir = tmp_path / "system-tailscale"
    sysdir.mkdir()
    (sysdir / "tailscaled.sock").write_text("")
    (sysdir / "daemon").write_text("1")
    (sysdir / "loggedin").write_text("1")
    monkeypatch.setattr(pl_service, "SYSTEM_SOCK", str(sysdir / "tailscaled.sock"))
    login_on(client)
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    st = wait(client, lambda s: s["phase"] == "on")
    assert st["url"] == "https://printfarm.tail1234.ts.net" and st["tailscale"]["system"]
    assert (sysdir / "funnel").exists() and not ts(client, "daemon").exists()  # no second Tailscale
    client.post("/api/publiclink/stop")
    assert not (sysdir / "funnel").exists() and (sysdir / "daemon").exists()   # only our address is taken off
    assert "off" in (sysdir / "calls").read_text()

    # the computer's Tailscale doesn't allow PrintFarm to change it: say the one command that fixes it
    (sysdir / "denied").write_text("1")
    client.post("/api/publiclink/start", json={"provider": "tailscale"})
    st = wait(client, lambda s: s["phase"] == "error")
    assert "tailscale set --operator=" in st["error"]
