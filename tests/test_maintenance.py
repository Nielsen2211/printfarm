"""Maintenance reminders, maintenance mode and its effect on the queue."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.maintenance import presets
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


def rewind(app, pid, days=10):
    """Pretend the tasks were last done ``days`` ago (jobs added by add_job then count)."""
    app.state.db.execute("UPDATE maint_tasks SET last_done_at = ? WHERE printer_id = ?", (time.time() - days * 86400, pid))
    app.state.maintenance.changed(pid)


def add_job(app, pid, hours, ago_h=0.0, outcome="success"):
    end = time.time() - ago_h * 3600
    app.state.db.execute("INSERT INTO print_jobs (printer_id, name, started_at, ended_at, outcome) VALUES (?,?,?,?,?)",
                         (pid, "x", end - hours * 3600, end, outcome))


def test_presets_by_model():
    assert presets.family("bambu", "P1S") == "bambu_corexy"
    assert presets.family("bambu", "A1 mini") == "bambu_a1"
    assert presets.family("bambu", "H2D") == "bambu_rails"
    assert presets.family("prusalink", "MK4S") == "prusa"
    assert presets.family("moonraker", "") == "klipper"
    assert presets.family("octoprint", "Ender 3") == "generic"
    keys = [t["preset"] for t in presets.recommended("bambu", "X1C")]
    assert "carbon_rods" in keys and "carbon_filter" in keys
    assert "carbon_filter" not in [t["preset"] for t in presets.recommended("bambu", "P1P")]
    assert "carbon_rods" not in [t["preset"] for t in presets.recommended("bambu", "A1")]
    for k, (name, how, h, j, d) in presets.TASKS.items():
        assert name and how and (h or j or d), k


def test_new_printer_gets_recommended_tasks_and_hours(client, app):
    pid = add_sim(client, model="P1S")
    o = client.get(f"/api/maintenance/printers/{pid}").json()
    names = [t["name"] for t in o["task_list"]]
    assert "Clean the X-axis carbon rods" in names and o["due"] == 0
    assert printer(client, pid)["maintenance"]["due"] == 0
    rewind(app, pid)
    add_job(app, pid, 150, ago_h=1)
    add_job(app, pid, 40, ago_h=0.5, outcome="cancelled")  # cancelled prints don't count
    app.state.maintenance.changed(pid)
    o = client.get(f"/api/maintenance/printers/{pid}").json()
    assert abs(o["hours_total"] - 150) < 0.1 and o["jobs_total"] == 1
    rods = next(t for t in o["task_list"] if t["preset"] == "carbon_rods")
    assert rods["status"] == "ok" and rods["since"]["hours"] == pytest.approx(150, abs=0.1)
    add_job(app, pid, 40, ago_h=0.2)  # 190 h of 200 -> soon
    app.state.maintenance.changed(pid)
    rods = next(t for t in client.get(f"/api/maintenance/printers/{pid}").json()["task_list"] if t["preset"] == "carbon_rods")
    assert rods["status"] == "soon" and rods["next"] == {"unit": "hours", "left": pytest.approx(10, abs=0.2)}


def test_due_notification_done_and_log(client, app):
    pid = add_sim(client, model="P1S")
    events = []
    app.state.manager.events.subscribe(lambda e, p, d: events.append((e, p, d)) if e.startswith("maintenance") else None)
    rewind(app, pid, 11)
    add_job(app, pid, 250, ago_h=1)
    fired = app.state.maintenance.check_due(pid)
    assert fired and any(e == "maintenance_due" for e, _, _ in events)
    assert app.state.maintenance.check_due(pid) == []  # only once
    o = client.get(f"/api/maintenance/printers/{pid}").json()
    due = [t for t in o["task_list"] if t["status"] == "due"]
    assert {t["preset"] for t in due} >= {"carbon_rods", "wiper", "extruder", "fans"}
    assert printer(client, pid)["maintenance"]["due"] == len(due)
    r = client.post(f"/api/maintenance/tasks/{due[0]['id']}/done", json={"note": "Brugte IPA"})
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["since"]["hours"] == 0
    log = client.get(f"/api/maintenance/log?printer_id={pid}").json()
    assert log[0]["note"] == "Brugte IPA" and log[0]["hours_total"] == pytest.approx(250, abs=0.1)


def test_custom_task_validation_edit_delete(client):
    pid = add_sim(client)
    assert client.post(f"/api/maintenance/printers/{pid}/tasks", json={"name": "Smør"}).status_code == 400
    assert client.post(f"/api/maintenance/printers/{pid}/tasks", json={"name": "", "every_days": 3}).status_code == 400
    r = client.post(f"/api/maintenance/printers/{pid}/tasks", json={"name": "Skift dyse", "every_jobs": 2, "last_done_days_ago": 10})
    assert r.status_code == 201
    t = r.json()
    assert t["since"]["days"] == pytest.approx(10, abs=0.01)
    r = client.put(f"/api/maintenance/tasks/{t['id']}", json={"name": "Skift dysen", "every_days": 5})
    assert r.json()["name"] == "Skift dysen" and r.json()["status"] == "due" and r.json()["every_jobs"] is None
    assert client.delete(f"/api/maintenance/tasks/{t['id']}").status_code == 204
    assert client.delete(f"/api/maintenance/tasks/{t['id']}").status_code == 404
    # recommended list marks what is there; adding again fills only the gaps
    pre = client.get(f"/api/maintenance/printers/{pid}/presets").json()
    assert all(x["added"] for x in pre["recommended"]) and pre["other"]
    assert client.post(f"/api/maintenance/printers/{pid}/presets").json()["added"] == 0


def test_hours_before_printfarm(client):
    pid = add_sim(client)
    r = client.put(f"/api/maintenance/printers/{pid}", json={"hours_offset": 812})
    assert r.json()["hours_total"] == 812


def test_maintenance_mode_keeps_printer_out_of_queue(client, app):
    pid = add_sim(client, model="P1S")
    r = client.post(f"/api/maintenance/printers/{pid}/mode", json={"on": True, "note": "Ny dyse"})
    assert r.json()["mode"] and r.json()["mode_note"] == "Ny dyse"
    p = printer(client, pid)
    assert not p["can_start"] and p["hold_reason"] == "In maintenance" and p["maintenance"]["mode"]
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    time.sleep(0.6)
    q = client.get(f"/api/queue/items/{item['id']}").json()
    assert q["printing"] == 0 and q["done"] == 0 and q["waiting"] == "In maintenance"
    plan = client.get("/api/queue/plan").json()
    row = next(x for x in plan["timeline"] if x["printer_id"] == pid)
    assert row["state"] == "off" and row["reason"] == "In maintenance" and not row["jobs"]
    # Danish browsers get the reason translated in error messages
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", b"G1")}, data={"options": "{}"},
                    headers={"X-Lang": "da"})
    assert r.status_code == 409
    # done: mark tasks done while leaving maintenance mode, queue starts by itself
    tid = client.get(f"/api/maintenance/printers/{pid}").json()["task_list"][0]["id"]
    client.post(f"/api/maintenance/printers/{pid}/mode", json={"on": False, "done_task_ids": [tid]})
    assert printer(client, pid)["hold_reason"] is None
    until(lambda: (lambda q: q["printing"] or q["done"])(client.get(f"/api/queue/items/{item['id']}").json()))
    assert client.get(f"/api/maintenance/log?printer_id={pid}").json()[0]["task_id"] == tid


def test_block_when_overdue_setting(client, app):
    pid = add_sim(client)
    client.post(f"/api/maintenance/printers/{pid}/tasks", json={"name": "Tjek", "every_days": 1, "last_done_days_ago": 3})
    assert printer(client, pid)["can_start"]
    client.put("/api/maintenance/settings", json={"block_overdue": True})
    p = printer(client, pid)
    assert not p["can_start"] and p["hold_reason"] == "Maintenance is overdue"


def test_module_off_means_no_effect(client):
    pid = add_sim(client)
    client.post(f"/api/maintenance/printers/{pid}/mode", json={"on": True})
    client.put("/api/settings", json={"modules.maintenance": False})
    p = printer(client, pid)
    assert p["can_start"] and p["maintenance"] is None


def test_notification_text(client, app):
    pid = add_sim(client, name="Bambu i stuen", model="P1S")
    sent = []

    async def fake(kind, cfg, msg):
        sent.append(msg)
    app.state.notify.sender = fake
    client.post("/api/notify/channels", json={"kind": "discord", "config": {"webhook_url": "https://discord.test/hook"}})
    rewind(app, pid, 11)
    add_job(app, pid, 250, ago_h=1)
    client.put(f"/api/maintenance/printers/{pid}", json={"hours_offset": 0})  # any request: runs on the loop
    client.portal.call(lambda: app.state.maintenance.check_due(pid))
    until(lambda: sent)
    assert sent[0]["title"] == "Bambu i stuen: maintenance due" and "Time to:" in sent[0]["body"]
