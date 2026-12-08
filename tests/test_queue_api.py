"""Library + queue end to end with simulated printers."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.queue import service as queue_service
from tests.queue_samples import bambu_3mf, bambu_gcode


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c


def until(fn, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timeout")


def add_sim(client, name="S1", model="", **cfg):
    r = client.post("/api/printers", json={"name": name, "kind": "simulator", "group": "Hylde", "model": model,
                                           "config": {"speed": 3600, **cfg}})
    return r.json()["id"]


def upload(client, name="krog.gcode", data=None, folder=""):
    r = client.post("/api/library/files", files=[("files", (name, data or bambu_gcode(time="2h 0m 0s")))], data={"folder": folder})
    assert r.status_code == 201, r.text
    return r.json()[0]


def printer(client, pid):
    return next(p for p in client.get("/api/printers").json() if p["id"] == pid)


def test_library_upload_list_dedupe_delete(client):
    f = upload(client, folder="Kroge")
    assert f["name"] == "krog" and f["est_time_s"] == 7200 and f["printer_model"] == "P1S" and not f["duplicate"]
    assert client.get(f["thumbnail_url"]).status_code == 200
    again = upload(client, "copy.gcode")
    assert again["duplicate"] and again["id"] == f["id"]
    assert [x["id"] for x in client.get("/api/library/files?q=kro").json()] == [f["id"]]
    assert client.get("/api/library/folders").json() == ["Kroge"]
    assert client.patch(f"/api/library/files/{f['id']}", json={"name": "Krog stor", "notes": "4 stk"}).json()["name"] == "Krog stor"
    assert client.get(f"/api/library/files/{f['id']}/download").content.startswith(b"; HEADER")
    assert client.post("/api/library/files", files=[("files", ("x.skp", b"solid"))]).status_code == 400
    assert client.delete(f"/api/library/files/{f['id']}").status_code == 204
    assert client.get("/api/library/files").json() == []


def test_queue_prints_all_copies_with_plate_clearing(client):
    client.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
    pid = add_sim(client)
    f = upload(client)
    events = []
    client.app.state.manager.events.subscribe(lambda e, p, d: e.startswith("queue_") and events.append((e, d)))
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 2, "tag": "business_run:7"}).json()[0]
    assert item["remaining"] == 2

    until(lambda: printer(client, pid)["needs"] == "clear_plate")
    it = client.get(f"/api/queue/items/{item['id']}").json()
    assert it["done"] == 1 and it["remaining"] == 1 and it["printing"] == 0
    assert it["waiting"] == "Waiting for a plate to be cleared"

    client.post(f"/api/printers/{pid}/clear-plate")  # the queue starts the next copy by itself
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["status"] == "done")
    names = [e for e, _ in events]
    assert names.count("queue_item_started") == 2 and names.count("queue_item_finished") == 2 and "queue_item_done" in names
    assert all(d["tag"] == "business_run:7" for _, d in events)
    assert client.get("/api/library/files").json()[0]["print_count"] == 2
    assert len(client.get("/api/queue/runs").json()) == 2
    assert client.get("/api/queue/items").json() == []
    assert client.get("/api/queue/items?status=done").json()[0]["id"] == item["id"]


def test_failed_copy_goes_back_and_hold_after_repeats(client):
    client.put("/api/queue/settings", json={"max_failures": 2})
    pid = add_sim(client, fail_rate=1000)
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3}).json()[0]
    until(lambda: printer(client, pid)["needs"] == "failed")
    it = client.get(f"/api/queue/items/{item['id']}").json()
    assert it["failed"] == 1 and it["remaining"] == 3 and not it["held"]
    client.post(f"/api/printers/{pid}/clear-plate")
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["held"])
    it = client.get(f"/api/queue/items/{item['id']}").json()
    assert it["failed"] == 2 and "Failed 2 times" in it["hold_reason"]
    client.post(f"/api/printers/{pid}/clear-plate")
    time.sleep(0.4)
    assert printer(client, pid)["display_status"] == "ready"  # held: nothing new started
    assert client.patch(f"/api/queue/items/{item['id']}", json={"held": False}).json()["held"] is False


def test_matching_order_pause_and_manual_start(client):
    client.put("/api/queue/settings", json={"auto": False})
    p1 = add_sim(client, "A", model="A1", speed=1)
    p2 = add_sim(client, "B", model="P1S", speed=1)
    f = upload(client)  # sliced for P1S
    a = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    b = client.post("/api/queue/items", json={"file_id": f["id"], "priority": 1}).json()[0]
    c = client.post("/api/queue/items", json={"file_id": f["id"], "printer_id": p1, "options": {"any_model": True}}).json()[0]
    ids = [i["id"] for i in client.get("/api/queue/items").json()]
    assert ids == [b["id"], a["id"], c["id"]]  # high priority first
    full = client.get(f"/api/queue/items/{a['id']}").json()
    assert {x["printer"]: x["ok"] for x in full["fits"]} == {"A": False, "B": True}
    assert full["waiting"] == "Auto start is paused"

    client.post("/api/queue/order", json={"ids": [c["id"]]})
    assert [i["id"] for i in client.get("/api/queue/items").json()] == [b["id"], c["id"], a["id"]]  # priority still first

    # Print now on the wrong model is refused, on the right one it starts
    r = client.post(f"/api/queue/items/{a['id']}/start", json={"printer_id": p1})
    assert r.status_code == 409 and "P1S" in r.json()["detail"]
    r = client.post(f"/api/queue/items/{a['id']}/start", json={"printer_id": p2})
    assert r.status_code == 200 and r.json()["printing"] == 1
    until(lambda: printer(client, p2)["state"]["status"] == "printing")

    # Automatic start: only the item pinned to A (any model) fits printer A
    client.put("/api/queue/settings", json={"auto": True})
    until(lambda: client.get(f"/api/queue/items/{c['id']}").json()["printing"] == 1)
    assert client.get(f"/api/queue/items/{b['id']}").json()["printing"] == 0


def test_printer_opt_out_and_plan(client):
    pid = add_sim(client, speed=1)
    client.put(f"/api/queue/printers/{pid}", json={"auto": False})
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3}).json()[0]
    time.sleep(0.4)
    assert client.get(f"/api/queue/items/{item['id']}").json()["printing"] == 0
    plan = client.get("/api/queue/plan").json()
    assert plan["timeline"][0]["reason"] == "Auto start turned off"
    client.put(f"/api/queue/printers/{pid}", json={"auto": True})
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["printing"] == 1)
    plan = client.get("/api/queue/plan").json()
    tl = plan["timeline"][0]
    assert tl["current"] and len(tl["jobs"]) == 2
    assert plan["eta"][str(item["id"])] > time.time()
    assert any(r["starts"] for r in plan["rounds"])


def test_multi_plate_3mf_and_cancel_by_tag(client):
    add_sim(client, speed=1)
    client.put("/api/queue/settings", json={"auto": False})
    f = upload(client, "sæt.gcode.3mf", bambu_3mf())
    assert len(f["plates"]) == 2 and f["filament_types"] == ["PLA", "PETG"]
    items = client.post("/api/queue/items", json={"file_id": f["id"], "plate": 0, "tag": "t1"}).json()
    assert [i["name"] for i in items] == ["sæt · plade 1", "sæt · plade 2"]
    assert items[1]["est_time_s"] == 7200
    assert client.get(items[1]["thumbnail_url"]).status_code == 200
    assert client.post("/api/queue/items", json={"file_id": f["id"], "plate": 5}).status_code == 400
    assert client.app.state.queue.cancel_by_tag("t1") == 2
    assert client.get("/api/queue/items").json() == []
    r = client.delete(f"/api/library/files/{f['id']}")
    assert r.status_code == 204


def test_unsliced_3mf_is_not_sent_to_real_printers(client):
    pid = client.post("/api/printers", json={"name": "Bam", "kind": "bambu", "enabled": False,
                                             "config": {"host": "10.0.0.5", "serial": "A", "access_code": "1"}}).json()["id"]
    f = upload(client, "raw.3mf", bambu_3mf(sliced=False))
    assert f["sliced"] is False
    item = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    pv = client.app.state.manager.printer_view(pid)
    # it is never sent as it is; with OrcaSlicer installed the queue slices it for the printer (test_queue_slicing.py)
    assert client.app.state.queue.fits(pv, item) == (False, "Install OrcaSlicer to slice in the queue (Settings → Slicer)")


def test_file_in_queue_cannot_be_deleted(client):
    client.put("/api/queue/settings", json={"auto": False})
    f = upload(client)
    client.post("/api/queue/items", json={"file_id": f["id"]})
    assert client.delete(f"/api/library/files/{f['id']}").status_code == 409
    assert client.delete(f"/api/library/files/{f['id']}?force=true").status_code == 204
    assert client.get("/api/queue/items").json() == []


def test_settings_validation_and_status(client):
    assert client.put("/api/queue/settings", json={"schedule": {"mode": "rounds", "rounds": []}}).status_code == 400
    r = client.put("/api/queue/settings", json={"schedule": {"mode": "rounds", "rounds": [{"time": "8:00", "days": [0, 1]}]}})
    assert r.json()["schedule"]["rounds"] == [{"time": "08:00", "days": [0, 1]}]
    s = client.get("/api/queue/status").json()
    assert s["counts"]["items"] == 0 and s["schedule"]["mode"] == "rounds"
    assert client.get("/api/queue/plan").json()["next_round"] is not None


def test_matcher_hook_can_veto_a_printer(client):
    q = client.app.state.queue
    seen = []

    def only_b(pv, item):
        seen.append(item)
        return (pv["name"] == "B", "Forkert filament")

    q.add_matcher(only_b)
    client.put("/api/queue/settings", json={"auto": False})
    add_sim(client, "A", speed=1)
    pb = add_sim(client, "B", speed=1)
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    full = client.get(f"/api/queue/items/{item['id']}").json()
    assert {x["printer"]: x["reason"] for x in full["fits"]} == {"A": "Forkert filament", "B": None}
    assert seen[0]["filament_type"] == "PLA" and seen[0]["colors"] == ["#FF0000"] and seen[0]["filament_g"] == 11.5
    client.put("/api/queue/settings", json={"auto": True})
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["runs"])
    assert client.get(f"/api/queue/items/{item['id']}").json()["runs"][0]["printer_id"] == pb


def test_queue_module_off_means_no_automatic_start(client):
    client.app.state.settings.set("modules.queue", False)
    pid = add_sim(client, speed=1)
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    time.sleep(0.5)
    assert client.get(f"/api/queue/items/{item['id']}").json()["printing"] == 0
    client.app.state.settings.set("modules.queue", True)
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["printing"] == 1)
    assert printer(client, pid)["state"]["status"] == "printing"


def test_upcoming_next_job_per_printer(client):
    pid = add_sim(client, speed=1)
    other = add_sim(client, "S2", speed=1)
    client.put(f"/api/queue/printers/{other}", json={"auto": False})
    up = client.get("/api/queue/upcoming").json()
    assert up["counts"]["items"] == 0 and up["starts"] == []
    assert up["printers"][str(pid)] == {"next": None, "reason": None, "auto": True}   # empty queue: nothing to explain
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3, "printer_id": pid}).json()[0]
    until(lambda: client.get(f"/api/queue/items/{item['id']}").json()["printing"] == 1)
    up = client.get("/api/queue/upcoming").json()
    nxt = up["printers"][str(pid)]["next"]
    assert nxt["item_id"] == item["id"] and nxt["start"] > up["now"] and nxt["name"] == item["name"]
    assert up["printers"][str(other)] == {"next": None, "reason": "Auto start turned off", "auto": False}
    assert [s["printer"] for s in up["starts"]] == ["S1", "S1"]
    assert up["counts"] == {"items": 1, "copies_left": 2, "held": 0, "printing": 1}
    client.patch(f"/api/queue/items/{item['id']}", json={"held": True})
    up = client.get("/api/queue/upcoming").json()
    assert up["printers"][str(pid)]["next"] is None and up["counts"]["held"] == 1


def test_plan_next_visit_includes_paused_and_error_printers(client):
    paused = add_sim(client, "Paused one", initial="paused")
    broken = add_sim(client, "Broken one", initial="error")
    add_sim(client, "Fine one")
    plan = client.get("/api/queue/plan").json()
    first = next(r for r in plan["rounds"] if r["plates"] or r["starts"] or r["attention"])
    att = {a["printer_id"]: a for a in first["attention"]}
    assert set(att) == {paused, broken}
    assert att[paused]["status"] == "paused" and att[paused]["reason"]
    assert att[broken]["status"] == "error" and att[broken]["reason"]
    assert all("attention" in r for r in plan["rounds"])


def test_item_no_printer_can_print_is_flagged_and_left_out_of_eta(client):
    """A file sliced for a printer you don't have says so plainly, instead of "Over 2 days"."""
    client.put("/api/queue/settings", json={"auto": False})
    add_sim(client, "A", model="Ender-3")
    add_sim(client, "B", model="MK4S")
    f = upload(client)  # sliced for P1S
    a = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    it = next(i for i in client.get("/api/queue/items").json() if i["id"] == a["id"])
    assert it["blocked"] == "It is sliced for P1S, and none of your printers is one. Slice it again for one of them."
    assert client.get(f"/api/queue/items/{a['id']}").json()["blocked"] == it["blocked"]

    # A printer that fits, only not right now (held item), is not "can't be printed"
    b = add_sim(client, "C", model="P1S")
    client.patch(f"/api/queue/items/{a['id']}", json={"held": True})
    it = client.get(f"/api/queue/items/{a['id']}").json()
    assert it["blocked"] is None and it["waiting"]
    # Pinned to the one printer that fits: still printable
    client.patch(f"/api/queue/items/{a['id']}", json={"held": False, "printer_id": b})
    assert client.get(f"/api/queue/items/{a['id']}").json()["blocked"] is None
