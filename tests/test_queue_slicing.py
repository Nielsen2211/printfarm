"""One upload for everything: 3D models in the print queue are sliced for the printer that gets them, and the
result is kept so the next copy with the same printer preset and settings prints right away."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.queue import service as queue_service
from app.slicer import engine as E
from app.slicer.models import cube_stl
from tests.test_queue_api import add_sim, printer, until

FAKE = Path(__file__).parent / "fake_orca" / "orca-slicer"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    monkeypatch.setenv("FAKE_ORCA_LOG", str(tmp_path / "orca.log"))
    monkeypatch.delenv("FAKE_ORCA_FAIL", raising=False)
    monkeypatch.setattr(E.Engine, "_system", lambda self: None)
    with TestClient(create_app(tmp_path)) as c:
        c.tmp = tmp_path
        c.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
        yield c


def use_fake(client):
    assert client.put("/api/slicer/path", json={"path": str(FAKE)}).json()["installed"]


def model(client, name="Krog.stl"):
    r = client.post("/api/library/files", files=[("files", (name, cube_stl()))], data={"folder": "Kroge"})
    assert r.status_code == 201, r.text
    return r.json()[0]


def slices(client):
    log = client.tmp / "orca.log"
    return [json.loads(x) for x in log.read_text().splitlines() if '"args"' in x] if log.exists() else []


def item(client, iid):
    return client.get(f"/api/queue/items/{iid}").json()


def test_model_waits_without_the_slicer(client):
    pid = add_sim(client, "P1", model="P1S")
    f = model(client)
    it = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    v = item(client, it["id"])
    assert v["needs_slicing"] and v["waiting"] == "Install OrcaSlicer to slice in the queue (Settings → Slicer)"
    assert not next(x for x in v["fits"] if x["printer_id"] == pid)["ok"]


def test_model_is_sliced_once_and_printed_on_two_printers(client):
    use_fake(client)
    a, b = add_sim(client, "P1", model="P1S"), add_sim(client, "P2", model="P1S")
    f = model(client)
    it = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 2}).json()[0]
    # both printers get a copy; one slice serves both (same printer preset, filament and settings)
    v = until(lambda: (x := item(client, it["id"]))["printing"] == 2 and x)
    assert len(slices(client)) == 1
    sliced = [x for x in client.get("/api/library/files").json() if x["sliced"]]
    assert len(sliced) == 1 and sliced[0]["folder"] == "Kroge" and sliced[0]["sliced_from"]["file_id"] == f["id"]
    assert {r["printer_id"] for r in v["runs"]} == {a, b}
    # the next copy uses the kept result: no new slice
    client.patch(f"/api/queue/items/{it['id']}", json={"copies": 3})
    until(lambda: printer(client, a)["needs"] == "clear_plate", timeout=15)
    client.post(f"/api/printers/{a}/clear-plate")
    until(lambda: item(client, it["id"])["status"] == "done" or item(client, it["id"])["printing"] >= 1, timeout=15)
    assert len(slices(client)) == 1
    assert client.get(f"/api/library/files/{f['id']}").json()["print_count"] >= 2     # counted on the model


def test_printer_choices_change_the_slice(client):
    use_fake(client)
    pid = add_sim(client, "P1", model="P1S")
    f = model(client)
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    # the last choice in the slice dialog for this printer is what the queue slices with
    client.app.state.slicer.remember(pid, {"machine": o["machine"], "process": o["levels"]["fine"],
                                           "filament": o["filament"], "supports": "off", "infill": 30, "walls": 3})
    it = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    until(lambda: item(client, it["id"])["printing"] == 1)
    proc = next(json.loads(x)["process"] for x in (client.tmp / "orca.log").read_text().splitlines() if '"process"' in x)
    assert proc["inherits"] == o["levels"]["fine"] and proc["wall_loops"] == "3" and proc["sparse_infill_density"] == "30%"


def test_failed_slice_holds_the_item(client, monkeypatch):
    use_fake(client)
    monkeypatch.setenv("FAKE_ORCA_FAIL", "-50")
    add_sim(client, "P1", model="P1S")
    f = model(client)
    it = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    v = until(lambda: (x := item(client, it["id"]))["held"] and x)
    assert v["hold_reason"].startswith("Slicing failed") and v["preparing"] == [] and v["printing"] == 0
    log = client.get("/api/queue/status").json()["log"]
    assert any("couldn't be sliced" in x["text"] for x in log)


def test_print_now_slices_first(client):
    use_fake(client)
    client.put("/api/queue/settings", json={"auto": False})
    pid = add_sim(client, "P1", model="P1S")
    f = model(client)
    it = client.post("/api/queue/items", json={"file_id": f["id"], "printer_id": pid, "held": True, "top": True}).json()[0]
    r = client.post(f"/api/queue/items/{it['id']}/start", json={"printer_id": pid})
    assert r.status_code == 200, r.text
    assert r.json()["start"] == "slicing" and r.json()["preparing"][0]["printer_id"] == pid
    # auto start is off, but a "Print now" starts by itself when its slice is done
    until(lambda: item(client, it["id"])["printing"] == 1)
