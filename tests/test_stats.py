"""Statistics: how long finished printers wait for the plate to be cleared, and how much each printer is used."""
import time

from tests.test_filament import GCODE, add_sim, client, wait_for  # noqa: F401  (client is a fixture)


def finish(client, pid):
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("krog.gcode", GCODE)}, data={"options": '{"duration_s": 3600}'})
    assert r.status_code == 200, r.text
    wait_for(client, pid, lambda p: p["needs"] == "clear_plate")
    return client.get("/api/stats/jobs").json()[0]


def test_wait_for_plate_and_utilisation(client):
    pid = add_sim(client)
    job = finish(client, pid)
    # still waiting: the wait so far counts
    assert job["wait_hours"] is not None and job["cleared_at"] is None
    time.sleep(0.2)
    assert client.post(f"/api/printers/{pid}/clear-plate").status_code == 200
    job = client.get("/api/stats/jobs").json()[0]
    assert job["cleared_at"] and job["cleared_at"] >= job["ended_at"]
    assert job["wait_hours"] == round((job["cleared_at"] - job["ended_at"]) / 3600, 3)

    # clearing again does not move the time
    db = client.app.state.manager.db
    first = job["cleared_at"]
    client.app.state.stats.on_event("plate_cleared", pid, {})
    assert db.one("SELECT cleared_at FROM stats_job_notes WHERE job_id = ?", (job["id"],))["cleared_at"] == first

    # a known one-hour wait shows up in the totals and per printer
    db.execute("UPDATE stats_job_notes SET cleared_at = ? WHERE job_id = ?", (job["ended_at"] + 3600, job["id"]))
    s = client.get("/api/stats/summary?days=7").json()
    assert s["totals"]["waits"] == 1 and s["totals"]["avg_wait_min"] == 60 and s["totals"]["wait_hours"] == 1.0
    p = s["per_printer"][0]
    assert p["avg_wait_min"] == 60 and 0 <= p["utilization"] <= 100 and 0 < p["waiting"] <= 100


def test_wait_ends_when_next_print_starts(client):
    pid = add_sim(client)
    job = finish(client, pid)
    svc = client.app.state.stats
    assert svc._waiting.get(pid) == job["id"]
    svc.on_event("job_started", pid, {"job_id": job["id"] + 1})
    assert pid not in svc._waiting
    row = client.app.state.manager.db.one("SELECT cleared_at FROM stats_job_notes WHERE job_id = ?", (job["id"],))
    assert row["cleared_at"]

