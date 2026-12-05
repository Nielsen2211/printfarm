"""Queue + business together: a production run goes through the real queue and simulated printers."""
from tests.test_queue_api import client, until, add_sim, upload, printer  # noqa: F401  (fixture + helpers)


def test_production_run_prints_through_the_queue(client):  # noqa: F811
    client.put("/api/business/settings", json={"enabled": True})
    client.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
    pid = add_sim(client)
    f = upload(client)
    p = client.post("/api/business/products", json={"name": "Krog", "units_per_plate": 4, "plate_minutes": 120, "filament_g": 50,
                                                     "price": 25, "file_id": f["id"]}).json()
    run = client.post("/api/business/runs", json={"product_id": p["id"], "target": 8}).json()
    r = client.post(f"/api/business/runs/{run['id']}/queue", json={})
    assert r.status_code == 200, r.text
    items = client.get(f"/api/queue/items?tag=business_run:{run['id']}").json()
    assert len(items) == 1 and items[0]["copies"] == 2

    until(lambda: printer(client, pid)["needs"] == "clear_plate")
    until(lambda: client.get(f"/api/business/runs/{run['id']}").json()["good"] == 4)
    client.post(f"/api/printers/{pid}/clear-plate")
    until(lambda: client.get(f"/api/business/runs/{run['id']}").json()["good"] == 8)
    assert client.get(f"/api/queue/items?tag=business_run:{run['id']}&status=done").json()[0]["done"] == 2
