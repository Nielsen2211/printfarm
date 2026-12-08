"""Files sliced for one Bambu model may print on similar models (app/queue/compat.py)."""
import pytest

from app.queue.compat import model_key, runs_on
from tests.test_queue_api import add_sim, client, upload  # noqa: F401 (client is the fixture)


def test_model_names_become_one_key():
    assert model_key("Bambu Lab X1 Carbon") == model_key("X1C") == "x1c"
    assert model_key("Bambu Lab P1S") == "p1s"
    assert model_key("A1 mini") == "a1mini"


@pytest.mark.parametrize("sliced, printer", [
    ("P1S", "P1P"), ("P1P", "P1S"), ("P1S", "X1C"), ("P1P", "X1E"), ("Bambu Lab P1S", "X1 Carbon"),
    ("X1 Carbon", "X1C"), ("X1C", "X1E"), ("X1E", "X1"), ("A1", "A1"), ("MK4", "MK4S"), ("", "P1S"), ("P1S", ""),
])
def test_runs_on(sliced, printer):
    assert runs_on(sliced, printer)


@pytest.mark.parametrize("sliced, printer", [
    ("X1C", "P1S"), ("X1E", "P1P"),           # lidar in the start G-code
    ("A1", "A1 mini"), ("A1 mini", "A1"),     # not the same machine though the name is in it
    ("P1S", "A1"), ("A1", "P1S"), ("P1S", "P2S"), ("P2S", "P1S"), ("X1C", "H2D"), ("H2D", "H2S"),
    ("P1S", "MK4"), ("MK4", "Ender-3"),
])
def test_does_not_run_on(sliced, printer):
    assert not runs_on(sliced, printer)


def test_queue_sends_p1s_file_to_x1c(client):
    client.put("/api/queue/settings", json={"auto": False})
    add_sim(client, "A", model="X1C", speed=1)
    add_sim(client, "B", model="A1 mini", speed=1)
    f = upload(client)  # sliced for P1S
    it = client.post("/api/queue/items", json={"file_id": f["id"]}).json()[0]
    fits = {x["printer"]: (x["ok"], x.get("why")) for x in client.get(f"/api/queue/items/{it['id']}").json()["fits"]}
    assert fits["A"][0] is True and fits["B"][0] is False
