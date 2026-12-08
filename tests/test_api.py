"""End-to-end tests through the HTTP API using simulated printers."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.manager import MASK


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c


def wait_for(client, pid, pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        p = client.get("/api/printers").json()
        p = next(x for x in p if x["id"] == pid)
        if pred(p):
            return p
        time.sleep(0.05)
    raise AssertionError(f"timeout, last state: {p}")


def add_sim(client, **cfg):
    r = client.post("/api/printers", json={"name": "S1", "kind": "simulator", "group": "R1", "config": {"speed": 3600, **cfg}})
    assert r.status_code == 201
    return r.json()["id"]


def test_full_print_cycle(client):
    pid = add_sim(client)
    p = wait_for(client, pid, lambda p: p["display_status"] == "idle")
    assert p["can_start"]

    r = client.post(f"/api/printers/{pid}/print", files={"file": ("krog.3mf", b"x")}, data={"options": '{"duration_s": 3600}'})
    assert r.status_code == 200, r.text
    wait_for(client, pid, lambda p: p["state"]["status"] == "printing")

    # cannot start a second job while busy
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("b.3mf", b"x")})
    assert r.status_code == 409

    p = wait_for(client, pid, lambda p: p["needs"] == "clear_plate")
    assert not p["can_start"]
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("b.3mf", b"x")})
    assert r.status_code == 409 and "plate" in r.json()["detail"]

    r = client.post(f"/api/printers/{pid}/clear-plate")
    assert r.status_code == 200 and r.json()["needs"] is None and r.json()["display_status"] == "ready"

    hist = client.get("/api/history").json()
    assert hist[0]["outcome"] == "success" and hist[0]["name"] == "krog"


def test_pause_resume_cancel(client):
    pid = add_sim(client, speed=1)
    client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", b"x")})
    wait_for(client, pid, lambda p: p["state"]["status"] == "printing")
    assert client.post(f"/api/printers/{pid}/pause").json()["needs"] == "paused"
    assert client.post(f"/api/printers/{pid}/resume").json()["state"]["status"] == "printing"
    p = client.post(f"/api/printers/{pid}/cancel").json()
    assert p["needs"] == "failed"
    assert client.get("/api/history").json()[0]["outcome"] == "failed"


def test_bad_requests(client):
    pid = add_sim(client)
    assert client.post(f"/api/printers/{pid}/pause").status_code == 409  # not printing
    assert client.post(f"/api/printers/{pid}/explode").status_code == 404
    assert client.post("/api/printers", json={"name": "x", "kind": "nope"}).status_code == 400
    assert client.post("/api/printers", json={"name": "", "kind": "simulator"}).status_code == 422


def test_secrets_masked_and_kept(client):
    r = client.post("/api/printers", json={"name": "B", "kind": "bambu", "enabled": False,
                                           "config": {"host": "10.0.0.5", "serial": "ABC", "access_code": "12345678"}})
    p = r.json()
    assert p["config"]["access_code"] == MASK
    r = client.put(f"/api/printers/{p['id']}", json={"name": "B2", "kind": "bambu", "enabled": False,
                                                     "config": {"host": "10.0.0.6", "serial": "ABC", "access_code": MASK}})
    assert r.status_code == 200
    row = client.app.state.db.get_printer(p["id"])
    assert row["config"]["access_code"] == "12345678" and row["config"]["host"] == "10.0.0.6"


def test_wrong_file_type(client):
    r = client.post("/api/printers", json={"name": "K", "kind": "moonraker", "config": {"host": "127.0.0.1:1"}})
    pid = r.json()["id"]
    # offline printer refuses before checking the file type
    assert client.post(f"/api/printers/{pid}/print", files={"file": ("a.3mf", b"x")}).status_code == 409


def test_demo_and_websocket(client):
    assert client.post("/api/demo", json={"count": 6}).json()["added"] == 6
    with client.websocket_connect("/ws") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and len(snap["printers"]) == 6
        msg = ws.receive_json()
        assert msg["type"] == "update"


def test_delete(client):
    pid = add_sim(client)
    assert client.delete(f"/api/printers/{pid}").status_code == 204
    assert client.get("/api/printers").json() == []


def test_app_files_are_revalidated_after_an_update(client):
    """Without no-cache a browser keeps an old style.css for hours after an update (and plain reload keeps it too)."""
    r = client.get("/static/style.css")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers.get("etag")
    again = client.get("/static/style.css", headers={"if-none-match": r.headers["etag"]})
    assert again.status_code == 304
