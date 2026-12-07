"""Automatic plate changers: swap after success, stop on failure or empty stack, plan the night."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.queue import planner
from app.queue import service as queue_service
from app.queue.schedule import Schedule
from tests.queue_samples import bambu_gcode
from tests.test_queue_api import add_sim, printer, until, upload


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    return create_app(tmp_path)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        c.put("/api/settings", json={"modules.plateswap": True})
        yield c


def item(client, iid):
    return client.get(f"/api/queue/items/{iid}").json()


def test_devices_and_validation(client):
    devs = {d["key"]: d for d in client.get("/api/plateswap/devices").json()}
    assert {"swapmod", "platecycler", "printomat", "autofarm3d", "pushoff", "klipper_macro"} <= set(devs)
    pid = add_sim(client)
    assert client.put(f"/api/plateswap/printers/{pid}", json={"device": "nope"}).status_code == 400
    assert client.put(f"/api/plateswap/printers/{pid}", json={"device": "other", "method": "command"}).status_code == 400
    assert client.put("/api/plateswap/printers/999", json={"device": "swapmod"}).status_code == 404
    v = client.put(f"/api/plateswap/printers/{pid}", json={"device": "swapmod"}).json()
    assert v["capacity"] == 3 and v["plates_left"] == 3 and v["method"] == "in_file"
    v = client.put(f"/api/plateswap/printers/{pid}", json={"device": "pushoff"}).json()
    assert v["capacity"] == 0 and v["plates_left"] is None
    assert printer(client, pid)["plate_swap"]["device"] == "pushoff"
    client.delete(f"/api/plateswap/printers/{pid}")
    assert printer(client, pid)["plate_swap"] is None


def test_queue_runs_through_plates_then_waits_for_refill(client, app):
    pid = add_sim(client, model="P1S")
    client.put(f"/api/plateswap/printers/{pid}", json={"device": "swapmod", "capacity": 2, "wait_s": 0})
    f = upload(client)
    it = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3}).json()[0]
    until(lambda: item(client, it["id"])["done"] == 2, timeout=20)
    p = until(lambda: (lambda p: p if p["hold_reason"] else None)(printer(client, pid)))
    assert p["hold_reason"] == "No empty plates left in the plate changer"
    assert p["plate_swap"]["plates_left"] == 0 and not p["plate_clear_pending"] and p["display_status"] == "ready"
    assert item(client, it["id"])["waiting"] == "No empty plates left in the plate changer"
    hist = client.get(f"/api/plateswap/log?printer_id={pid}").json()
    assert [h["kind"] for h in hist][:3] == ["empty", "swap", "swap"]
    # refill: the last copy prints and the stack goes down again
    assert client.post(f"/api/plateswap/printers/{pid}/refill", json={}).json()["plates_left"] == 2
    until(lambda: item(client, it["id"])["done"] == 3, timeout=20)
    until(lambda: printer(client, pid)["plate_swap"]["plates_left"] == 1)


def test_failed_print_is_not_swapped(client, app):
    pid = add_sim(client)
    client.put(f"/api/plateswap/printers/{pid}", json={"device": "pushoff", "wait_s": 0})
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", bambu_gcode(time="2h 0m 0s"))},
                    data={"options": '{"duration_s": 100000}'})
    assert r.status_code < 300, r.text
    until(lambda: printer(client, pid)["state"]["status"] == "printing")
    client.post(f"/api/printers/{pid}/cancel")
    p = until(lambda: (lambda p: p if p["needs"] == "failed" else None)(printer(client, pid)))
    time.sleep(0.4)
    assert printer(client, pid)["plate_clear_pending"]
    assert client.get(f"/api/plateswap/log?printer_id={pid}").json()[0]["kind"] == "not_swapped"


def test_klipper_macro_is_sent(client, app):
    pid = add_sim(client)
    v = client.put(f"/api/plateswap/printers/{pid}", json={"device": "klipper_macro", "wait_s": 0}).json()
    assert v["method"] == "command" and v["command"] == "SWAP_PLATE"
    client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", b"G1")}, data={"options": '{"duration_s": 2}'})
    until(lambda: app.state.manager.printers[pid].adapter.gcode_sent == ["SWAP_PLATE"])
    until(lambda: not printer(client, pid)["plate_clear_pending"] and printer(client, pid)["state"]["status"] == "finished")
    assert printer(client, pid)["plate_swap"]["swaps_total"] == 1


def test_swap_command_failure_notifies_and_keeps_plate(client, app):
    pid = add_sim(client)
    client.put(f"/api/plateswap/printers/{pid}", json={"device": "klipper_macro", "wait_s": 0})
    events = []
    app.state.manager.events.subscribe(lambda e, p, d: events.append(e))

    async def boom(script):
        raise RuntimeError("macro SWAP_PLATE not found")
    app.state.manager.printers[pid].adapter.send_gcode = boom
    client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", b"G1")}, data={"options": '{"duration_s": 2}'})
    until(lambda: "plate_swap_failed" in events)
    p = printer(client, pid)
    assert p["plate_clear_pending"] and "not found" in p["plate_swap"]["last_error"]


def test_recovery_after_restart(client, app, monkeypatch):
    pid = add_sim(client)
    client.put(f"/api/plateswap/printers/{pid}", json={"device": "swapmod", "wait_s": 0})
    app.state.plateswap.on_event = lambda *a: None  # pretend Spoolmill was down when the print ended
    app.state.manager.events._handlers = [h for h in app.state.manager.events._handlers
                                          if getattr(h, "__self__", None) is not app.state.plateswap]
    client.post(f"/api/printers/{pid}/print", files={"file": ("a.gcode", b"G1")}, data={"options": '{"duration_s": 2}'})
    until(lambda: printer(client, pid)["plate_clear_pending"])
    from app.plateswap import service as ps
    monkeypatch.setattr(ps, "RECOVER_EVERY_S", 0)
    assert client.portal.call(app.state.plateswap.recover) == [pid]
    assert not printer(client, pid)["plate_clear_pending"]
    assert printer(client, pid)["plate_swap"]["plates_left"] == 2


# ---- planner -----------------------------------------------------------------------------------
def ts(day, hh, mm=0):
    from datetime import datetime
    return datetime(2026, 12, day, hh, mm).timestamp()


DAY = Schedule(mode="continuous", awake_from="07:00", awake_to="23:00")
ok = lambda p, it: (True, None)  # noqa: E731


def items(n, hours=2):
    return [{"id": i, "name": f"j{i}", "est_time_s": hours * 3600, "priority": 0, "remaining": 1, "held": False}
            for i in range(1, n + 1)]


def test_planner_runs_night_with_changer_until_plates_run_out():
    now = ts(7, 22)
    p = {"id": 1, "plan_state": "free", "plate_swap": {"capacity": 3, "plates_left": 3, "wait_s": 60}}
    plan = planner.simulate(now, [p], items(6), DAY, ok, 24 * 3600)
    starts = [a["start"] for a in plan.assignments]
    # three swaps through the night, then the 4th print ends with the stack empty -> waits until 07:00
    assert starts[:4] == [now, now + 2 * 3600 + 60, now + 4 * 3600 + 120, now + 6 * 3600 + 180]
    assert starts[4] == ts(8, 7)
    assert [c["auto"] for c in plan.clears][:4] == [True, True, True, False]
    assert p["plate_swap"]["plates_left"] == 3  # input not changed


def test_planner_without_changer_waits_for_morning():
    now = ts(7, 22)
    plan = planner.simulate(now, [{"id": 1, "plan_state": "free"}], items(2), DAY, ok, 24 * 3600)
    assert plan.assignments[1]["start"] == ts(8, 7)


def test_pick_ignores_owner_day_with_changer():
    # at 22:00 without a changer the long job wins (finishes when you wake up); with one, queue order wins
    its = [{"id": 1, "name": "a", "est_time_s": 3600, "priority": 0, "remaining": 1, "held": False},
           {"id": 2, "name": "b", "est_time_s": 9 * 3600, "priority": 0, "remaining": 1, "held": False}]
    assert planner.pick({}, its, ts(7, 22), DAY, ok)["id"] == 2
    assert planner.pick({"plate_swap": {"capacity": 0}}, its, ts(7, 22), DAY, ok)["id"] == 1


def test_queue_plan_marks_changer_printers(client):
    pid = add_sim(client)
    client.put(f"/api/plateswap/printers/{pid}", json={"device": "pushoff", "wait_s": 0})
    plan = client.get("/api/queue/plan").json()
    assert next(r for r in plan["timeline"] if r["printer_id"] == pid)["state"] == "free"
