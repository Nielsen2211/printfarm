"""A print that ends while the printer (or Spoolmill) is offline: ask, don't guess "stopped" and print it again."""
from app.models import PrinterState, Status
from tests.test_queue_api import add_sim, client, printer, until, upload  # noqa: F401 (client is a fixture)


def queued_print(client):
    client.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
    pid = add_sim(client, speed=1)  # slow: still printing when we look away
    f = upload(client)
    item = client.post("/api/queue/items", json={"file_id": f["id"], "copies": 1}).json()[0]
    until(lambda: printer(client, pid)["state"]["status"] == "printing")
    return pid, item["id"]


def lose_sight(client, pid):
    """Spoolmill restarts the connection; the simulator comes back idle, like a printer that finished and went idle."""
    client.portal.call(client.app.state.manager.reload, pid)
    until(lambda: printer(client, pid)["needs"] == "ask_finished")


def item(client, iid):
    return client.get(f"/api/queue/items/{iid}").json()


def hold_simulator(client, pid):
    """Stop the simulator's own updates, so only the states a test sends reach the manager (no race with its ticks)."""
    client.portal.call(client.app.state.manager.printers[pid].adapter.stop)


def last_job(client, pid):
    return client.get(f"/api/history?printer_id={pid}").json()[0]


def test_idle_after_offline_asks_instead_of_counting_it_as_stopped(client):
    pid, iid = queued_print(client)
    lose_sight(client, pid)
    p = printer(client, pid)
    assert not p["can_start"]                   # the queue must not start the copy again meanwhile
    assert last_job(client, pid)["ended_at"] is None
    assert item(client, iid)["failed"] == 0

    r = client.post(f"/api/printers/{pid}/did-finish")
    assert r.status_code == 200 and r.json()["needs"] == "clear_plate"
    assert last_job(client, pid)["outcome"] == "success"
    assert item(client, iid)["status"] == "done"
    assert client.post(f"/api/printers/{pid}/did-finish").status_code == 409  # nothing left to answer


def test_answer_no_puts_the_copy_back(client):
    pid, iid = queued_print(client)
    client.put(f"/api/queue/printers/{pid}", json={"auto": False})  # keep the copy waiting so we can look at it
    lose_sight(client, pid)
    r = client.post(f"/api/printers/{pid}/did-not-finish")
    assert r.status_code == 200 and r.json()["needs"] is None
    assert last_job(client, pid)["outcome"] == "cancelled"
    it = item(client, iid)
    assert it["done"] == 0 and it["status"] == "queued"


def test_printing_again_after_a_blip_keeps_the_same_job(client):
    pid, iid = queued_print(client)
    manager = client.app.state.manager
    hold_simulator(client, pid)
    job = last_job(client, pid)["id"]
    client.portal.call(manager._on_state, pid, PrinterState(status=Status.OFFLINE))
    client.portal.call(manager._on_state, pid, PrinterState(status=Status.IDLE))
    assert printer(client, pid)["needs"] == "ask_finished"
    client.portal.call(manager._on_state, pid, PrinterState(status=Status.PRINTING, job_name="krog"))
    assert printer(client, pid)["needs"] is None
    assert last_job(client, pid)["id"] == job and last_job(client, pid)["ended_at"] is None


def test_stopped_while_watching_is_still_cancelled(client):
    pid, iid = queued_print(client)
    manager = client.app.state.manager
    hold_simulator(client, pid)
    client.portal.call(manager._on_state, pid, PrinterState(status=Status.IDLE))
    assert printer(client, pid)["needs"] is None
    assert last_job(client, pid)["outcome"] == "cancelled"
