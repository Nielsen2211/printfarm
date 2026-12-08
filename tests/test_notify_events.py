"""Notifications for offline during a print, a queue file put on hold and an empty queue."""
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.queue import service as queue_service
from tests.test_queue_api import add_sim, printer, until, upload


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    return create_app(tmp_path)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


def capture(client, app, events=None):
    sent = []

    async def fake(kind, cfg, msg):
        sent.append(msg)
    app.state.notify.sender = fake
    body = {"kind": "discord", "config": {"webhook_url": "https://discord.test/hook"}}
    if events is not None:
        body["events"] = events
    assert client.post("/api/notify/channels", json=body).status_code in (200, 201)
    return sent


def test_new_kinds_are_on_by_default_and_listed(client, app):
    capture(client, app)
    ch = client.get("/api/notify/channels").json()[0]
    assert {"print_offline", "queue_item_held", "queue_empty"} <= set(ch["events"])
    assert "printer_offline" not in ch["events"]  # plain offline stays off by default
    keys = [e["key"] for e in client.get("/api/notify/info").json()["events"]]
    assert {"print_offline", "queue_item_held", "queue_empty"} <= set(keys)


def test_offline_during_print_is_sent_once(client, app):
    pid = add_sim(client, name="Prusa")
    sent = capture(client, app, events=["print_offline", "printer_offline"])
    bus = app.state.manager.events
    client.portal.call(lambda: bus.emit("state_changed", pid, {"old": "printing", "new": "offline"}))
    until(lambda: sent)
    client.portal.call(lambda: None)
    assert [m["event"] for m in sent] == ["print_offline"]  # not also the plain offline message
    assert sent[0]["title"] == "Prusa: offline during a print" and sent[0]["priority"] == "high"


def test_offline_while_idle_is_not_a_print_problem(client, app):
    pid = add_sim(client, name="Prusa")
    sent = capture(client, app, events=["print_offline", "printer_offline"])
    bus = app.state.manager.events
    client.portal.call(lambda: bus.emit("state_changed", pid, {"old": "idle", "new": "offline"}))
    until(lambda: sent)
    assert [m["event"] for m in sent] == ["printer_offline"]


def test_queue_hold_and_empty_can_be_turned_off(client, app):
    sent = capture(client, app, events=["print_done"])
    bus = app.state.manager.events
    client.portal.call(lambda: bus.emit("queue_item_held", 1, {"name": "krog", "failures": 3}))
    client.portal.call(lambda: bus.emit("queue_empty", 0, {"name": "krog"}))
    client.portal.call(lambda: None)
    assert not [m for m in sent if m["event"].startswith("queue_")]


def test_queue_item_held_after_repeated_failures(client, app):
    sent = capture(client, app, events=["queue_item_held"])
    client.put("/api/queue/settings", json={"max_failures": 2})
    pid = add_sim(client, fail_rate=1000)
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3}).json()[0]
    until(lambda: printer(client, pid)["needs"] == "failed")
    client.post(f"/api/printers/{pid}/clear-plate")
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["held"])
    until(lambda: sent)
    assert sent[0]["title"] == "Queue: file put on hold" and "failed 2 times in a row" in sent[0]["body"]
    assert len(sent) == 1


def test_queue_empty_after_last_copy(client, app):
    sent = capture(client, app, events=["queue_empty"])
    client.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
    pid = add_sim(client)
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 2}).json()[0]
    until(lambda: printer(client, pid)["needs"] == "clear_plate")
    assert not sent  # one copy still to go
    client.post(f"/api/printers/{pid}/clear-plate")
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["status"] == "done")
    until(lambda: sent)
    assert [m["title"] for m in sent] == ["Queue is empty"] and "krog was the last job" in sent[0]["body"]
