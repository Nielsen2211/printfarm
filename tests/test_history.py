"""History: real print time (not the moment Spoolmill noticed the print), filters, and one print by id."""
import time

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.models import PrinterState, Status, job_elapsed


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield c


def wait(pred, timeout=6):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timeout")


def add_sim(client, name="S1", **cfg):
    r = client.post("/api/printers", json={"name": name, "kind": "simulator", "config": {"speed": 3600, **cfg}})
    assert r.status_code == 201
    return r.json()["id"]


def test_job_elapsed_prefers_printer_then_estimates():
    assert job_elapsed(PrinterState(status=Status.PRINTING, elapsed_s=900, progress=50, remaining_s=60)) == 900
    assert job_elapsed(PrinterState(status=Status.PRINTING, progress=75, remaining_s=600)) == pytest.approx(1800)
    assert job_elapsed(PrinterState(status=Status.PRINTING, progress=0, remaining_s=600)) is None
    assert job_elapsed(PrinterState(status=Status.PRINTING)) is None


def test_duration_is_the_printers_print_time(client):
    """A one-hour print in the fast simulator takes about a second of real time, but the history says one hour."""
    pid = add_sim(client)
    wait(lambda: client.get("/api/history").status_code == 200 and
         next(p for p in client.get("/api/printers").json() if p["id"] == pid)["display_status"] == "idle")
    r = client.post(f"/api/printers/{pid}/print", files={"file": ("hook.3mf", b"x")}, data={"options": '{"duration_s": 3600}'})
    assert r.status_code == 200, r.text
    job = wait(lambda: next((j for j in client.get("/api/history").json() if j["outcome"]), None))
    assert 3500 <= job["ended_at"] - job["started_at"] <= 3700


def test_print_seen_halfway_counts_from_its_real_start(client):
    """Spoolmill was off when the print began: the start is the printer's start, not when Spoolmill saw it."""
    add_sim(client, speed=1, initial="printing", job_name="Bracket", duration_s=7200)
    job = wait(lambda: next(iter(client.get("/api/history").json()), None))
    p = next(iter(client.get("/api/printers").json()))
    ran = p["state"]["elapsed_s"]
    assert ran > 300  # the simulator starts 5-90 % in
    assert abs((time.time() - job["started_at"]) - ran) < 30


def test_filters_search_paging_and_one_print(client):
    db = client.app.state.manager.db
    a = add_sim(client, name="A1")
    b = add_sim(client, name="B1")
    now = time.time()
    ids = []
    for i, (pid, name, outcome) in enumerate([(a, "Hook", "success"), (a, "Lamp shade", "failed"),
                                              (b, "Hook_v2", "cancelled"), (b, "Vase", None)]):
        jid = db.start_job(pid, name, now - 7200 + i * 600)
        if outcome:
            db.execute("UPDATE print_jobs SET ended_at = ?, outcome = ? WHERE id = ?", (now - 7000 + i * 600, outcome, jid))
        ids.append(jid)

    def names(**q):
        return [j["name"] for j in client.get("/api/stats/jobs", params={"days": 0, **q}).json()]

    assert names() == ["Vase", "Hook_v2", "Lamp shade", "Hook"]
    assert names(printer_id=a) == ["Lamp shade", "Hook"]
    assert names(outcome="failed") == ["Lamp shade"]
    assert names(outcome="running") == ["Vase"]
    assert names(q="hook") == ["Hook_v2", "Hook"]
    assert names(q="_") == ["Hook_v2"]          # LIKE wildcards are plain text
    first = client.get("/api/stats/jobs", params={"days": 0, "limit": 2}).json()
    assert names(limit=2, before=first[-1]["started_at"]) == ["Lamp shade", "Hook"]

    j = client.get(f"/api/stats/jobs/{ids[1]}").json()
    assert j["name"] == "Lamp shade" and j["printer_name"] == "A1" and j["outcome"] == "failed"
    assert j["hours"] == pytest.approx(200 / 3600, abs=0.01) and "currency" in j
    assert client.get("/api/stats/jobs/999999").status_code == 404
