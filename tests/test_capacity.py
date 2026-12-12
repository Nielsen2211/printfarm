"""Capacity calendar: one plan for every run and order on the same printers (app/business/capacity.py)."""
import time

from tests.test_queue_api import client, add_sim, upload, until  # noqa: F401  (fixture + helpers)

H = 3600
ALL_DAY = {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}


def setup(client, schedule=ALL_DAY, auto=False):  # noqa: F811
    client.put("/api/business/settings", json={"enabled": True})
    client.put("/api/queue/settings", json={"auto": auto, "schedule": schedule})


def product(client, name="Krog", upp=1, minutes=120, **kw):  # noqa: F811
    r = client.post("/api/business/products", json={"name": name, "units_per_plate": upp, "plate_minutes": minutes, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def cal(client):  # noqa: F811
    r = client.get("/api/business/capacity")
    assert r.status_code == 200, r.text
    return r.json()


def demand(c, key):
    return next(d for d in c["demands"] if d["key"] == key)


def until_printers(client, n):  # noqa: F811
    until(lambda: len(cal(client)["printers"]) == n)


def test_runs_share_the_printers_earliest_deadline_first(client):  # noqa: F811
    setup(client)
    add_sim(client, "S1")
    add_sim(client, "S2")
    until_printers(client, 2)
    p = product(client)
    late = client.post("/api/business/runs", json={"product_id": p["id"], "target": 4, "due_date": "2099-12-31"}).json()
    soon = client.post("/api/business/runs", json={"product_id": p["id"], "target": 4, "due_date": "2099-01-01"}).json()
    now = time.time()
    c = cal(client)
    a, b = demand(c, f"run:{soon['id']}"), demand(c, f"run:{late['id']}")
    # 4 plates of 2 h on 2 printers = 4 h for the first, then 4 h more for the second (not 4 h each)
    assert abs(a["finish"] - (now + 4 * H)) < 120
    assert abs(b["finish"] - (now + 8 * H)) < 120
    assert a["state"] == b["state"] == "ok" and a["pace"] == "product"
    assert c["days"][0]["units"] + c["days"][1]["units"] == 8
    assert sum(d["plates"] for d in c["days"]) == 8


def test_order_without_a_run_is_planned_and_flagged(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    p = product(client, upp=2, minutes=600)
    tomorrow = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
    o = client.post("/api/business/orders", json={"lines": [{"product_id": p["id"], "qty": 20}], "due_date": tomorrow}).json()
    c = cal(client)
    d = demand(c, f"order:{o['id']}:{p['id']}")
    assert d["plates"] == 10 and d["state"] == "risk"   # 100 h of printing on one printer
    order = next(x for x in c["orders"] if x["id"] == o["id"])
    assert order["state"] == "risk" and order["slack_days"] < 0
    assert c["at_risk"] == 1

    # a run for the order replaces the order's own demand; the order follows the run
    run = client.post(f"/api/business/orders/{o['id']}/produce", json={}).json()[0]
    c = cal(client)
    assert not [x for x in c["demands"] if x["kind"] == "order"]
    assert demand(c, f"run:{run['id']}")["order_id"] == o["id"]
    assert next(x for x in c["orders"] if x["id"] == o["id"])["state"] == "risk"


def test_stock_run_covers_an_order(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    p = product(client)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 3}).json()
    o = client.post("/api/business/orders", json={"lines": [{"product_id": p["id"], "qty": 2}], "due_date": "2099-01-01"}).json()
    c = cal(client)
    assert not [x for x in c["demands"] if x["kind"] == "order"]
    order = next(x for x in c["orders"] if x["id"] == o["id"])
    # 2 of the 3 plates are enough for the order
    assert abs(order["finish"] - (time.time() + 4 * H)) < 120 and order["state"] == "ok"
    assert abs(demand(c, f"run:{run['id']}")["finish"] - (time.time() + 6 * H)) < 120


def test_queue_jobs_come_first(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    f = upload(client)  # a 2 h file
    client.post("/api/queue/items", json={"file_id": f["id"], "copies": 3})
    p = product(client)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 1}).json()
    now = time.time()
    d = demand(cal(client), f"run:{run['id']}")
    assert abs(d["finish"] - (now + 8 * H)) < 120


def test_queued_run_uses_the_file_estimate(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    f = upload(client)  # the file says 2 h, the product says 10 min
    p = product(client, minutes=10, file_id=f["id"])
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 2, "send_to_queue": True}).json()
    now = time.time()
    d = demand(cal(client), f"run:{run['id']}")
    assert d["pace"] == "file" and d["queue_plates"] == 2
    assert abs(d["finish"] - (now + 4 * H)) < 120


def test_paused_and_left_out_printers_are_not_counted(client):  # noqa: F811
    setup(client)
    add_sim(client, "S1")
    paused = add_sim(client, "S2", initial="paused")
    until(lambda: len(cal(client)["left_out"]) == 1)
    c = cal(client)
    assert [x["id"] for x in c["printers"]] != [paused] and c["left_out"][0]["reason"] == "Paused"
    client.put("/api/business/settings", json={"capacity_printers": [paused]})
    p = product(client)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 1, "due_date": "2099-01-01"}).json()
    c = cal(client)
    assert c["printers"] == [] and demand(c, f"run:{run['id']}")["finish"] is None


def test_working_hours_slow_it_down(client):  # noqa: F811
    setup(client, schedule={"mode": "rounds", "rounds": [{"time": "07:30", "days": [0, 1, 2, 3, 4, 5, 6]}]})
    add_sim(client)
    until_printers(client, 1)
    p = product(client)
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 3}).json()
    d = demand(cal(client), f"run:{run['id']}")
    # one plate is changed a day: the third plate can't start before the second morning round
    assert d["finish"] - time.time() > 24 * H


def test_failed_plates_add_plates(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    p = product(client)
    old = client.post("/api/business/runs", json={"product_id": p["id"], "target": 100}).json()
    client.post(f"/api/business/runs/{old['id']}/register", json={"good": 8, "plates_ok": 8, "plates_failed": 2})
    client.patch(f"/api/business/runs/{old['id']}", json={"status": "done"})
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 8}).json()
    now = time.time()
    d = demand(cal(client), f"run:{run['id']}")
    assert d["fail_pct"] == 20.0
    assert abs(d["finish"] - (now + 10 * 2 * H)) < 120   # 8 / 0.8 = 10 plates


def test_ask_when_can_i_deliver(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    p = product(client)
    client.post(f"/api/business/products/{p['id']}/stock", json={"qty": 4})
    in2days = time.strftime("%Y-%m-%d", time.localtime(time.time() + 2 * 86400))
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 10, "due_date": in2days}).json()
    r = client.get(f"/api/business/capacity/ask?product_id={p['id']}&qty=10&by={in2days}")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["from_stock"] == 4 and a["to_make"] == 6 and a["plates"] == 6
    now = time.time()
    # after the run (10 plates = 20 h) and then 6 plates = 12 h; first: 12 h
    assert abs(a["after_others"]["finish"] - (now + 32 * H)) < 120
    assert abs(a["first"]["finish"] - (now + 12 * H)) < 120
    assert a["first"]["finish"] < a["after_others"]["finish"]
    assert a["first"]["pushed"] == [] or a["first"]["pushed"][0]["key"] == f"run:{run['id']}"
    tight = client.get(f"/api/business/capacity/ask?product_id={p['id']}&qty=4").json()
    assert tight["to_make"] == 0 and tight["after_others"]["finish_day"] == time.strftime("%Y-%m-%d")
    assert client.get(f"/api/business/capacity/ask?product_id={p['id']}&qty=0").status_code == 400
    assert client.get(f"/api/business/capacity/ask?product_id={p['id']}&qty=2&by=nope").status_code == 400


def test_ask_first_names_the_orders_it_pushes(client):  # noqa: F811
    setup(client)
    add_sim(client)
    until_printers(client, 1)
    p = product(client)
    tomorrow = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
    o = client.post("/api/business/orders", json={"lines": [{"product_id": p["id"], "qty": 3}], "due_date": tomorrow}).json()
    a = client.get(f"/api/business/capacity/ask?product_id={p['id']}&qty=24").json()
    # 3 plates = 6 h fits before tomorrow; with 24 plates (48 h) first the order would be late
    assert [x["key"] for x in a["first"]["pushed"]] == [f"order:{o['id']}:{p['id']}"]
    assert a["after_others"]["pushed"] == []
