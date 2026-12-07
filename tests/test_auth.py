"""Login, sessions, the guard on the API/WebSocket, and remote-access helpers."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth import remote
from app.auth.service import AuthService, Limiter, check_password, describe_device, hash_password
from app.db import Database
from app.main import create_app

PW = "korrekt hest batteri"


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c


def enable(client, pw=PW, remember=True):
    r = client.post("/api/auth/password", json={"new": pw, "remember": remember})
    assert r.status_code == 200, r.text
    return r


def test_open_until_a_password_is_set(client):
    st = client.get("/api/auth/status").json()
    assert st == {"enabled": False, "logged_in": True, "session_id": None, "min_length": 8, "name": "",
                  "has_username": False}
    assert client.get("/api/printers").status_code == 200


def test_setting_a_password_logs_this_device_in_and_locks_others(client, tmp_path):
    r = enable(client)
    assert "pf_session" in r.cookies or client.cookies.get("pf_session")
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=lax" in r.headers["set-cookie"].lower()
    assert client.get("/api/printers").status_code == 200
    assert client.get("/api/auth/status").json()["logged_in"] is True

    other = TestClient(client.app)
    r = other.get("/api/printers")
    assert r.status_code == 401
    assert r.json()["detail"] == "Log in to continue."
    assert other.post("/api/printers/1/cancel").status_code == 401
    # the app shell, login API and install files stay reachable
    for path in ("/", "/api/auth/status", "/api/info", "/static/app.js", "/manifest.webmanifest", "/sw.js"):
        assert other.get(path).status_code == 200, path
    assert other.get("/api/auth/status").json() == {"enabled": True, "logged_in": False, "session_id": None, "min_length": 8, "name": "",
                                                    "has_username": False}


def test_password_rules(client):
    assert client.post("/api/auth/password", json={"new": "kort"}).status_code == 400
    assert client.post("/api/auth/password", json={"new": " mellemrum foran"}).status_code == 400
    enable(client)
    # changing needs the current password
    r = client.post("/api/auth/password", json={"new": "en helt ny kode", "current": "forkert!!"})
    assert r.status_code == 403
    assert client.post("/api/auth/password", json={"new": "en helt ny kode", "current": PW}).status_code == 200


def test_login_logout(client):
    enable(client)
    other = TestClient(client.app)
    r = other.post("/api/auth/login", json={"password": "forkert kode"})
    assert r.status_code == 401 and r.json()["detail"].startswith("Wrong password")
    r = other.post("/api/auth/login", json={"password": PW, "remember": False})
    assert r.status_code == 200
    assert "max-age" not in r.headers["set-cookie"].lower()  # browser session only
    assert other.get("/api/printers").status_code == 200
    other.post("/api/auth/logout")
    other.cookies.clear()
    assert other.get("/api/printers").status_code == 401


def test_remember_me_cookie_lasts(client):
    r = enable(client, remember=True)
    assert "max-age=7776000" in r.headers["set-cookie"].lower()


def test_brute_force_is_slowed_down(client):
    enable(client)
    other = TestClient(client.app)
    codes = [other.post("/api/auth/login", json={"password": f"forkert {i}"}).status_code for i in range(6)]
    assert codes[:5] == [401] * 5
    assert codes[5] == 429
    # even the right password waits while locked
    r = other.post("/api/auth/login", json={"password": PW})
    assert r.status_code == 429 and "Try again in" in r.json()["detail"]


def test_limiter_backoff():
    lim = Limiter()
    for _ in range(4):
        lim.failed("a", now=1000)
    assert lim.wait_s("a", now=1000) == 0
    lim.failed("a", now=1000)
    assert lim.wait_s("a", now=1000) == 30
    lim.failed("a", now=1000)
    assert lim.wait_s("a", now=1000) == 60
    for _ in range(10):
        lim.failed("a", now=1000)
    assert lim.wait_s("a", now=1000) == 900
    assert lim.wait_s("b", now=1000) == 0
    lim.ok("a")
    assert lim.wait_s("a", now=1000) == 0


def test_sessions_list_and_revoke(client):
    enable(client)
    phone = TestClient(client.app, headers={"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile Safari/604.1"})
    assert phone.post("/api/auth/login", json={"password": PW}).status_code == 200
    ss = client.get("/api/auth/sessions").json()
    assert len(ss) == 2
    assert sum(s["current"] for s in ss) == 1
    assert any(s["device"] == "iPhone · Safari" for s in ss)
    assert "token_hash" not in ss[0]
    phone_id = next(s["id"] for s in ss if not s["current"])
    assert client.delete(f"/api/auth/sessions/{phone_id}").status_code == 204
    assert phone.get("/api/printers").status_code == 401

    assert phone.post("/api/auth/login", json={"password": PW}).status_code == 200
    assert client.post("/api/auth/sessions/revoke-others").json() == {"logged_out": 1}
    assert phone.get("/api/printers").status_code == 401
    assert client.get("/api/printers").status_code == 200


def test_changing_password_logs_out_other_devices(client):
    enable(client)
    phone = TestClient(client.app)
    phone.post("/api/auth/login", json={"password": PW})
    assert client.post("/api/auth/password", json={"new": "endnu en ny kode", "current": PW}).status_code == 200
    assert phone.get("/api/printers").status_code == 401
    assert client.get("/api/printers").status_code == 200


def test_remove_password(client):
    enable(client)
    assert client.post("/api/auth/password/remove", json={"current": "forkert kode"}).status_code == 403
    assert client.post("/api/auth/password/remove", json={"current": PW}).status_code == 200
    assert TestClient(client.app).get("/api/printers").status_code == 200


def test_websocket_needs_login(client):
    enable(client)
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
    other = TestClient(client.app)
    with pytest.raises(WebSocketDisconnect) as e:
        with other.websocket_connect("/ws") as ws:
            ws.receive_json()
    assert e.value.code == 4401


def test_cross_site_requests_are_blocked(client):
    # even without login: another website must not be able to cancel prints on your network
    r = client.post("/api/demo", json={"count": 1}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/demo", json={"count": 1}, headers={"origin": "http://testserver"})
    assert r.status_code == 201
    # behind a proxy such as `tailscale serve`
    r = client.post("/api/demo", json={"count": 1},
                    headers={"origin": "https://pi.tail1234.ts.net", "x-forwarded-host": "pi.tail1234.ts.net"})
    assert r.status_code == 201
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert e.value.code == 4403


def test_reset_turns_login_off(tmp_path):
    db = Database(tmp_path / "x.db")
    a = AuthService(db)
    a.set_password(PW)
    a.create_session(True)
    assert a.enabled and a.sessions()
    a.reset()
    assert not a.enabled and not a.sessions()


def test_password_hash():
    h = hash_password(PW)
    assert h.startswith("scrypt$") and PW not in h
    assert check_password(PW, h)
    assert not check_password("forkert", h)
    assert not check_password(PW, "noget vrøvl")
    assert hash_password(PW) != h  # salted


def test_describe_device():
    assert describe_device("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36") == "Android phone · Chrome"
    assert describe_device("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36 Edg/120") == "Windows PC · Edge"
    assert describe_device("") == "Unknown device"


def test_tailscale_parsing():
    st = remote.parse_status({"BackendState": "Running", "Self": {"DNSName": "printfarm.tail1234.ts.net.",
                                                                  "HostName": "printfarm", "TailscaleIPs": ["100.101.1.2"]}})
    assert st["running"] and st["name"] == "printfarm.tail1234.ts.net" and st["ips"] == ["100.101.1.2"]
    serve = {"TCP": {"443": {"HTTPS": True}},
             "Web": {"printfarm.tail1234.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8080"}}}}}
    assert remote.parse_serve(serve, 8080) == "https://printfarm.tail1234.ts.net"
    assert remote.parse_serve(serve, 9000) == ""
    assert remote.parse_serve({}, 8080) == ""
    assert remote.is_tailscale_ip("100.101.1.2") and not remote.is_tailscale_ip("192.168.1.5")


def test_remote_info(client):
    info = client.get("/api/auth/remote").json()
    assert set(info) >= {"lan", "tailscale", "this", "port", "auth"}
    assert "installed" in info["tailscale"]


def test_live_connection_closes_after_revoke(client, monkeypatch):
    from app.auth import routes
    monkeypatch.setattr(routes, "RECHECK_S", 0.0)
    enable(client)
    phone = TestClient(client.app)
    phone.post("/api/auth/login", json={"password": PW})
    with phone.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        client.post("/api/auth/sessions/revoke-others")
        client.post("/api/demo", json={"count": 1})  # makes the server push an update
        with pytest.raises(WebSocketDisconnect) as e:
            for _ in range(50):
                ws.receive_json()
        assert e.value.code == 4401


def test_danish_messages(client):
    enable(client)
    r = TestClient(client.app).get("/api/printers", headers={"x-lang": "da"})
    assert r.json()["detail"] == "Log ind for at fortsætte."


def test_username_and_password(client):
    r = client.post("/api/auth/password", json={"new": PW, "username": "  Rasmus  "})
    assert r.status_code == 200 and r.json()["username"] == "Rasmus"
    other = TestClient(client.app)
    st = other.get("/api/auth/status").json()
    assert st["has_username"] is True and "username" not in st   # never told to a stranger
    assert other.post("/api/auth/login", json={"password": PW}).status_code == 401
    r = other.post("/api/auth/login", json={"username": "someone", "password": PW})
    assert r.status_code == 401 and r.json()["detail"] == "Wrong username or password."
    assert other.post("/api/auth/login", json={"username": "rasmus", "password": PW}).status_code == 200
    # change the username: needs the password
    assert client.post("/api/auth/username", json={"username": "Print room", "current": "forkert!!"}).status_code == 403
    assert client.post("/api/auth/username", json={"username": " ", "current": PW}).status_code == 400
    assert client.post("/api/auth/username", json={"username": "Print room", "current": PW}).json()["username"] == "Print room"
    # changing the password keeps the username
    assert client.post("/api/auth/password", json={"new": "en helt ny kode", "current": PW}).json()["username"] == "Print room"


def test_old_install_without_username_logs_in_with_password(client):
    enable(client)
    other = TestClient(client.app)
    assert other.get("/api/auth/status").json()["has_username"] is False
    assert other.post("/api/auth/login", json={"username": "whatever", "password": PW}).status_code == 200


def test_reset_clears_username(client, tmp_path):
    client.post("/api/auth/password", json={"new": PW, "username": "rasmus"})
    client.app.state.auth.reset()
    assert client.get("/api/auth/status").json()["has_username"] is False
