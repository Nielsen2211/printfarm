"""Business module: box math, products, runs, stock, orders, packing, and the printer/queue hooks."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.business import packing
from app.business.service import norm_name
from app.main import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.put("/api/business/settings", json={"enabled": True})
        yield c


def product(c, **kw):
    body = {"name": "Krog", "units_per_plate": 10, "plate_minutes": 120, "filament_g": 200, "price": 25,
            "weight_g": 20, "length_mm": 50, "width_mm": 30, "height_mm": 20, **kw}
    r = c.post("/api/business/products", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def box(c, name="Lille", dims=(200, 150, 100), **kw):
    r = c.post("/api/business/boxes", json={"name": name, "length_mm": dims[0], "width_mm": dims[1],
                                            "height_mm": dims[2], **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ---- box math --------------------------------------------------------
def test_grid_count_uses_best_orientation():
    assert packing.grid_count((100, 100, 100), (50, 50, 50)) == 8
    assert packing.grid_count((100, 30, 30), (30, 100, 30)) == 1
    assert packing.grid_count((10, 10, 10), (11, 1, 1)) == 0


def test_plan_picks_cheapest_box_that_fits():
    small = packing.Box(1, "S", (100, 100, 100), cost=5)
    big = packing.Box(2, "L", (300, 300, 300), cost=12)
    item = packing.Item(1, "Kube", (50, 50, 50), 10)
    res = packing.plan([(item, 8)], [big, small])
    assert [p["box_name"] for p in res["packages"]] == ["S"]
    res = packing.plan([(item, 9)], [big, small])
    assert [p["box_name"] for p in res["packages"]] == ["L"]


def test_plan_splits_and_respects_weight():
    b = packing.Box(1, "S", (100, 100, 100), max_weight_g=50)
    item = packing.Item(1, "Kube", (50, 50, 50), 20)
    res = packing.plan([(item, 5)], [b])
    assert [p["units"] for p in res["packages"]] == [2, 2, 1]
    assert res["boxes_needed"] == {"S": 3}


def test_plan_reports_problems():
    b = packing.Box(1, "S", (100, 100, 100))
    res = packing.plan([(packing.Item(1, "Stor", (200, 10, 10), 1), 1), (packing.Item(2, "Ukendt", (0, 0, 0), 1), 2)], [b])
    assert {p["reason"] for p in res["problems"]} == {"too_big", "no_size"}
    assert res["packages"] == []


def test_plan_mixed_products():
    b = packing.Box(1, "M", (200, 200, 200))
    a = packing.Item(1, "A", (100, 100, 100), 10)
    s = packing.Item(2, "B", (20, 20, 20), 1)
    res = packing.plan([(a, 4), (s, 10)], [b])
    assert sum(p["units"] for p in res["packages"]) == 14
    for p in res["packages"]:
        assert p["fill_pct"] <= 100


def test_norm_name():
    assert norm_name("Krog 4-pak.gcode.3mf") == "krog 4-pak"
    assert norm_name("/sd/Krog.GCODE") == "krog"
    assert norm_name(None) == ""


# ---- settings ---------------------------------------------------------
def test_off_by_default(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        assert c.get("/api/business/settings").json()["enabled"] is False
        r = c.put("/api/business/settings", json={"enabled": True, "sender": {"name": "Min Farm"}})
        assert r.json()["enabled"] and r.json()["sender"]["name"] == "Min Farm" and r.json()["sender"]["country"] == "Danmark"


# ---- products and stock ----------------------------------------------
def test_filament_price_follows_the_filament_settings_until_set_here(client):
    client.put("/api/filament/settings", json={"default_price_per_kg": 220})
    assert client.get("/api/business/settings").json()["filament_price_per_kg"] == 220
    assert client.get("/api/business/price/rates").json()["price_per_kg"] == 220
    client.put("/api/business/settings", json={"filament_price_per_kg": 150})
    assert client.get("/api/business/settings").json()["filament_price_per_kg"] == 150



def test_product_costs_and_stock(client):
    p = product(client)
    assert p["cost_per_unit"] == 3.6  # 200 g / 10 units at 180 kr/kg, the filament price from setup
    assert p["margin_per_unit"] == 21.4
    assert p["minutes_per_unit"] == 12.0

    r = client.post(f"/api/business/products/{p['id']}/stock", json={"qty": 5})
    assert r.json()["on_hand"] == 5
    r = client.post(f"/api/business/products/{p['id']}/stock", json={"set_to": 12})
    assert r.json()["on_hand"] == 12
    r = client.post(f"/api/business/products/{p['id']}/stock", json={"qty": -20})
    assert r.status_code == 400
    moves = client.get(f"/api/business/stock/moves?product_id={p['id']}").json()
    assert [m["qty"] for m in moves] == [7, 5]

    assert client.post("/api/business/products", json={"name": "X", "sku": "A1"}).status_code == 201
    r = client.post("/api/business/products", json={"name": "Y", "sku": "A1"})
    assert r.status_code == 400 and "A1" in r.json()["detail"]


def test_low_stock_flag(client):
    p = product(client, min_stock=20)
    assert client.get(f"/api/business/products/{p['id']}").json()["low"]
    client.post("/api/business/runs", json={"product_id": p["id"], "target": 30})
    assert not client.get(f"/api/business/products/{p['id']}").json()["low"]


# ---- production runs -------------------------------------------------
def test_run_register_and_complete(client):
    p = product(client)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 25, "printers": 2}).json()
    assert run["plates_left"] == 3 and run["status"] == "active" and run["eta"]

    r = client.post(f"/api/business/runs/{run['id']}/register", json={"good": 10, "plates_ok": 1, "scrap": 2})
    assert r.json()["good"] == 10 and r.json()["remaining"] == 15 and r.json()["scrap_pct"] == 16.7
    assert client.get(f"/api/business/products/{p['id']}").json()["on_hand"] == 10

    r = client.post(f"/api/business/runs/{run['id']}/register", json={"good": 20})
    assert r.json()["status"] == "done" and r.json()["progress"] == 100.0
    assert client.post(f"/api/business/runs/{run['id']}/register", json={"good": 1}).status_code == 409

    r = client.delete(f"/api/business/runs/{run['id']}")
    assert r.status_code == 409


def test_run_counts_finished_prints_by_file_name(client):
    p = product(client, file_match="krog.3mf", units_per_plate=4)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 8}).json()
    pid = client.post("/api/printers", json={"name": "S1", "kind": "simulator", "config": {"speed": 3600}}).json()["id"]
    for _ in range(2):
        deadline = time.time() + 5
        while not next(x for x in client.get("/api/printers").json() if x["id"] == pid)["can_start"]:
            assert time.time() < deadline
            time.sleep(0.05)
        r = client.post(f"/api/printers/{pid}/print", files={"file": ("krog.3mf", b"x")}, data={"options": '{"duration_s": 600}'})
        assert r.status_code == 200, r.text
        deadline = time.time() + 5
        before = client.get(f"/api/business/runs/{run['id']}").json()["good"]
        while client.get(f"/api/business/runs/{run['id']}").json()["good"] == before:
            assert time.time() < deadline, "run was not counted"
            time.sleep(0.05)
        client.post(f"/api/printers/{pid}/clear-plate")
    r = client.get(f"/api/business/runs/{run['id']}").json()
    assert r["good"] == 8 and r["plates_ok"] == 2 and r["status"] == "done"


class FakeQueue:
    def __init__(self):
        self.added, self.cancelled = [], []

    def add_item(self, file_id, copies=1, priority=0, tag=None, printer_id=None, group=None, note=""):
        self.added.append({"file_id": file_id, "copies": copies, "tag": tag, "priority": priority})
        return len(self.added)

    def cancel_by_tag(self, tag):
        self.cancelled.append(tag)
        return 1

    def items(self, tag=None):
        return [{"id": i + 1, "remaining": a["copies"], "printing": 0, "tag": a["tag"]}
                for i, a in enumerate(self.added) if a["tag"] == tag]


def test_run_feeds_queue_and_counts_queue_events(client):
    q = FakeQueue()
    client.app.state.queue = q
    p = product(client, file_id=7, file_match="krog")
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 25, "send_to_queue": True}).json()
    assert q.added == [{"file_id": 7, "copies": 3, "tag": f"business_run:{run['id']}", "priority": 0}]
    assert run["queued"] and run["queue_remaining"] == 3
    assert client.post(f"/api/business/runs/{run['id']}/queue", json={}).status_code == 409  # already queued

    events = client.app.state.manager.events
    events.emit("queue_item_finished", 1, {"item_id": 1, "tag": f"business_run:{run['id']}", "outcome": "success"})
    events.emit("queue_item_finished", 1, {"item_id": 1, "tag": f"business_run:{run['id']}", "outcome": "failed"})
    events.emit("job_finished", 1, {"job_id": 1, "outcome": "success", "name": "krog"})  # same print: not counted twice
    r = client.get(f"/api/business/runs/{run['id']}").json()
    assert r["good"] == 10 and r["plates_ok"] == 1 and r["plates_failed"] == 1

    client.patch(f"/api/business/runs/{run['id']}", json={"status": "cancelled"})
    assert q.cancelled == [f"business_run:{run['id']}"]


def test_queue_missing_gives_clear_error(client):
    p = product(client, file_id=7)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 5}).json()
    r = client.post(f"/api/business/runs/{run['id']}/queue", json={})
    # the queue is installed, but file 7 is not in the library
    assert r.status_code == 409 and "library" in r.json()["detail"]


def test_events_ignored_when_disabled(client):
    p = product(client, file_match="krog")
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 5}).json()
    client.put("/api/business/settings", json={"enabled": False})
    client.app.state.manager.events.emit("job_finished", 1, {"job_id": 1, "outcome": "success", "name": "krog"})
    assert client.get(f"/api/business/runs/{run['id']}").json()["good"] == 0


# ---- orders, packing, shipping ---------------------------------------
def test_order_flow(client):
    p = product(client)
    box(client, "Lille", (200, 150, 100), cost=4, stock=10)
    box(client, "Stor", (400, 300, 200), cost=9)

    o = client.post("/api/business/orders", json={"customer": "Mette Hansen", "address": "Vej 1", "zip": "8000",
                                                  "city": "Aarhus", "lines": [{"product_id": p["id"], "qty": 30}]}).json()
    assert o["number"] == "1001" and o["state"] == "waiting" and o["missing_units"] == 30 and o["total"] == 750
    o2 = client.post("/api/business/orders", json={"customer": "B", "lines": [{"product_id": p["id"], "qty": 5}]}).json()
    assert o2["number"] == "1002"

    assert client.post(f"/api/business/orders/{o['id']}/pack").status_code == 409

    runs = client.post(f"/api/business/orders/{o['id']}/produce").json()
    assert len(runs) == 1 and runs[0]["target"] == 30 and runs[0]["order_id"] == o["id"]
    assert client.post(f"/api/business/orders/{o['id']}/produce").status_code == 409  # already in production

    client.post(f"/api/business/runs/{runs[0]['id']}/register", json={"good": 30})
    o = client.get(f"/api/business/orders/{o['id']}").json()
    assert o["state"] == "ready"
    assert client.get(f"/api/business/orders/{o2['id']}").json()["state"] == "waiting"  # first order took the stock

    plan = client.get(f"/api/business/orders/{o['id']}/boxes").json()
    # 50x30x20 mm units: 4*5*5 = 100 fit in the small box by size; 30 * 20 g is well under the weight limit
    assert plan["boxes_needed"] == {"Lille": 1} and plan["weight_g"] == 600

    o = client.post(f"/api/business/orders/{o['id']}/pack").json()
    assert o["state"] == "packed" and len(o["packages"]) == 1
    prod = client.get(f"/api/business/products/{p['id']}").json()
    assert prod["on_hand"] == 0 and prod["reserved"] == 5
    assert client.get("/api/business/boxes").json()[0]["stock"] == 9

    o = client.post(f"/api/business/orders/{o['id']}/unpack").json()
    assert o["state"] == "ready" and client.get("/api/business/boxes").json()[0]["stock"] == 10
    client.post(f"/api/business/orders/{o['id']}/pack")

    o = client.post(f"/api/business/orders/{o['id']}/ship", json={"carrier": "PostNord", "tracking": "00370712345"}).json()
    assert o["state"] == "shipped" and o["tracking"] == "00370712345"
    assert client.delete(f"/api/business/orders/{o['id']}").status_code == 409

    ov = client.get("/api/business/overview").json()
    assert ov["shipped_week"] == 1 and ov["produced_week"] == 30 and [x["id"] for x in ov["waiting"]] == [o2["id"]]


def test_order_validation_and_cancel(client):
    p = product(client)
    assert client.post("/api/business/orders", json={"lines": []}).status_code == 400
    assert client.post("/api/business/orders", json={"lines": [{"product_id": 999, "qty": 1}]}).status_code == 404
    assert client.get("/api/business/orders").json() == []  # failed create left nothing behind
    client.post(f"/api/business/products/{p['id']}/stock", json={"qty": 3})
    o = client.post("/api/business/orders", json={"number": "ETSY-1", "lines": [{"product_id": p["id"], "qty": 3, "unit_price": 20}]}).json()
    assert o["total"] == 60
    assert client.post("/api/business/orders", json={"number": "ETSY-1", "lines": [{"product_id": p["id"], "qty": 1}]}).status_code == 400
    client.post(f"/api/business/orders/{o['id']}/pack")
    o = client.post(f"/api/business/orders/{o['id']}/cancel").json()
    assert o["state"] == "cancelled"
    assert client.get(f"/api/business/products/{p['id']}").json()["on_hand"] == 3  # units went back on stock
    assert client.post(f"/api/business/orders/{o['id']}/reopen").json()["state"] == "ready"


def test_product_box_capacity(client):
    p = product(client)
    box(client, "Lille", (200, 150, 100), max_weight_g=500)
    caps = client.get(f"/api/business/products/{p['id']}").json()["boxes"]
    assert caps == [{"box_id": 1, "box_name": "Lille", "units": 25}]  # weight limit: 500 g / 20 g


def test_delete_product_in_use(client):
    p = product(client)
    client.post("/api/business/runs", json={"product_id": p["id"], "target": 5})
    assert client.delete(f"/api/business/products/{p['id']}").status_code == 409
    q = product(client, name="Ubrugt")
    assert client.delete(f"/api/business/products/{q['id']}").status_code == 204


def test_module_switch_is_shared(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        mod = next(m for m in c.get("/api/modules").json() if m["id"] == "business")
        assert mod["ready"] and not mod["enabled"]  # hobby profile: off
        c.put("/api/settings", json={"modules.business": True})
        assert c.get("/api/business/settings").json()["enabled"] is True
        c.put("/api/business/settings", json={"enabled": False, "currency": "DKK"})
        assert c.get("/api/settings").json()["modules.business"] is False
        assert c.get("/api/business/settings").json()["currency_code"] == "DKK"
