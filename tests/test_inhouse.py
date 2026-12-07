"""In-house production: colleagues request parts, the print room approves and prints them through the real queue."""
import json

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.queue import service as queue_service
from tests.test_queue_api import add_sim, printer, until, upload


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(queue_service, "TICK_S", 0.1)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/setup", json={"profile": "inhouse", "farm_name": "Fabrikken",
                                       "modules": {"inhouse": True, "queue": True}})
        assert r.status_code == 200, r.text
        c.put("/api/queue/settings", json={"schedule": {"mode": "continuous", "awake_from": "00:00", "awake_to": "00:00"}})
        yield c


def dept(c, name="Vedligehold", **kw):
    r = c.post("/api/inhouse/departments", json={"name": name, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def person(c, name="Ole", login="ole", department_id=None, role="requester", password="hemmelig1"):
    r = c.post("/api/inhouse/people", json={"name": name, "login": login, "department_id": department_id, "role": role,
                                             "password": password})
    assert r.status_code == 201, r.text
    return r.json()


def login(c, login="ole", password="hemmelig1"):
    c.cookies.clear()
    r = c.post("/api/inhouse/portal/login", json={"login": login, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def ask(c, files=None, **data):
    body = {"title": "Beslag", "qty": 2, **data}
    r = c.post("/api/inhouse/portal/requests", data={"data": json.dumps(body)}, files=files or [])
    assert r.status_code == 201, r.text
    return r.json()


def test_profile_and_module(client):
    s = client.get("/api/settings").json()
    assert s["profile"] == "inhouse" and s["modules.inhouse"]
    mods = {m["id"]: m for m in client.get("/api/modules").json()}
    assert mods["inhouse"]["ready"] and "inhouse" in mods["inhouse"]["default_for"]
    assert "inhouse" in mods["queue"]["default_for"] and "inhouse" not in mods["business"]["default_for"]
    assert client.get("/request").status_code == 200
    info = client.get("/api/inhouse/portal/info").json()
    assert info["enabled"] and info["name"] == "Fabrikken" and info["me"] is None


def test_portal_needs_its_own_login_and_never_reaches_the_print_room(client):
    client.post("/api/auth/password", json={"new": "ejerkode123"})  # the owner turns login on
    d = dept(client)
    person(client, department_id=d["id"])
    client.cookies.clear()
    # Logged out: the request page and its info work, everything else is closed.
    assert client.get("/request").status_code == 200
    assert client.get("/api/inhouse/portal/info").status_code == 200
    assert client.get("/api/inhouse/portal/requests").status_code == 401
    assert client.post("/api/inhouse/portal/login", json={"login": "ole", "password": "forkert"}).status_code == 401
    me = login(client)
    assert me["name"] == "Ole" and me["department"] == "Vedligehold"
    # A colleague's session opens only the request page's API, never the print room's.
    assert client.get("/api/inhouse/portal/requests").status_code == 200
    for path in ("/api/printers", "/api/inhouse/requests", "/api/queue/items", "/api/settings", "/api/inhouse/people"):
        assert client.get(path).status_code == 401, path
    assert client.get("/api/inhouse/portal/../requests").status_code in (401, 404)


def test_request_approve_print_ready_and_usage(client):
    d = dept(client, budget_g=1000)
    person(client, department_id=d["id"])
    pid = add_sim(client)
    f = upload(client)
    login(client)
    req = ask(client, cost_code="4410", project="Linje 2", priority="high", needed_by="2030-01-01")
    assert req["status"] == "new" and req["ref"] == "#1" and req["department"] == "Vedligehold"
    assert client.get("/api/inhouse/overview").json()["counts"]["new"] == 1

    # The print room picks a print file and approves: it goes to the queue and prints.
    r = client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "approve", "file_id": f["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] in ("queued", "printing")
    items = client.get(f"/api/queue/items?tag=inhouse:{req['id']}").json()
    assert items[0]["copies"] == 2 and items[0]["priority"] == 1
    until(lambda: client.get(f"/api/inhouse/requests/{req['id']}").json()["status"] == "printing")
    assert printer(client, pid)["inhouse"]["ref"] == "#1"
    until(lambda: printer(client, pid)["needs"] == "clear_plate")
    client.post(f"/api/printers/{pid}/clear-plate")
    # Printed is not ready: the print room checks the parts and releases them.
    until(lambda: client.get(f"/api/inhouse/requests/{req['id']}").json()["status"] == "printed")
    assert client.get("/api/inhouse/overview").json()["counts"]["to_decide"] == 1
    done = client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "release"}).json()
    assert done["status"] == "ready" and done["done_qty"] == 2 and done["grams"] > 0 and done["seconds"] > 0
    assert [e["status"] for e in done["events"] if e["kind"] == "status"] == ["new", "queued", "printing", "printed", "ready"]

    # The requester sees it as ready and picks it up.
    mine = client.get(f"/api/inhouse/portal/requests/{req['id']}").json()
    assert mine["status"] == "ready" and mine["mine"]
    assert client.post(f"/api/inhouse/portal/requests/{req['id']}/decide", json={"action": "collected"}).json()["status"] == "collected"

    u = client.get("/api/inhouse/usage").json()
    assert u["departments"][0]["name"] == "Vedligehold" and u["departments"][0]["grams"] == done["grams"]
    assert u["departments"][0]["parts"] == 2 and u["codes"][0]["cost_code"] == "4410"
    csv = client.get("/api/inhouse/usage.csv")
    assert csv.status_code == 200 and "4410" in csv.text and "Linje 2" in csv.text
    assert client.get("/api/inhouse/departments").json()[0]["month_g"] == done["grams"]
    st = client.get("/api/inhouse/stats").json()
    assert st["month_total"]["requests"] == 1 and st["month_total"]["parts"] == 2 and st["month_total"]["finished"] == 1
    assert st["month_total"]["cost"]["total"] > 0 and st["split"]["work"]["grams"] == done["grams"]
    assert sum(d["requests"] for d in st["series"]) == 1 and st["top"][0]["name"] == "Beslag"
    assert st["month_total"]["misprint_rate"] == 0


def test_spare_part_goes_straight_to_the_queue(client):
    d = dept(client)
    person(client, department_id=d["id"])
    add_sim(client)
    f = upload(client)
    part = client.post("/api/inhouse/parts", json={"name": "Kædeskærm", "file_id": f["id"], "location": "Pakkelinje 2"}).json()
    login(client)
    parts = client.get("/api/inhouse/portal/parts").json()
    assert parts[0]["name"] == "Kædeskærm" and parts[0]["file"]["id"] == f["id"]
    req = ask(client, title="", part_id=part["id"], qty=1)
    assert req["status"] in ("queued", "printing") and req["title"] == "Kædeskærm"
    assert client.get(f"/api/inhouse/portal/thumb/{f['id']}").status_code in (200, 404)
    # Over the limit it waits for approval like any other request.
    big = ask(client, title="", part_id=part["id"], qty=500)
    assert big["status"] == "new"


def test_question_reply_reject_cancel_and_permissions(client):
    d = dept(client)
    other = dept(client, "Kvalitet")
    person(client, department_id=d["id"])
    person(client, "Kim", "kim", other["id"])
    person(client, "Leder", "leder", d["id"], role="approver")
    login(client)
    req = ask(client, files=[("files", ("skitse.png", b"\x89PNG fake", "image/png")), ("files", ("del.stl", b"solid x"))])
    assert [a["filename"] for a in req["attachments"]] == ["skitse.png", "del.stl"]
    assert client.get(f"/api/inhouse/portal/files/{req['attachments'][1]['id']}").content == b"solid x"
    bad = client.post("/api/inhouse/portal/requests", data={"data": json.dumps({"title": "x"})}, files=[("files", ("a.exe", b"MZ"))])
    assert bad.status_code == 400

    r = client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "ask", "text": "Hvilken farve?"}).json()
    assert r["status"] == "question"
    r = client.post(f"/api/inhouse/portal/requests/{req['id']}/messages", json={"text": "Sort"}).json()
    assert r["status"] == "new" and r["events"][-1]["kind"] == "status"
    client.post(f"/api/inhouse/requests/{req['id']}/messages", json={"text": "Kun til os", "internal": True})
    assert all(e["text"] != "Kun til os" for e in client.get(f"/api/inhouse/portal/requests/{req['id']}").json()["events"])

    # Kim (another department) can't see it; the department's approver can, and can decide.
    login(client, "kim")
    assert client.get(f"/api/inhouse/portal/requests/{req['id']}").status_code == 404
    login(client, "leder")
    assert [x["id"] for x in client.get("/api/inhouse/portal/approve").json()] == [req["id"]]
    seen = client.get(f"/api/inhouse/portal/requests/{req['id']}").json()
    assert seen["can_decide"] and not seen["mine"]
    assert client.post(f"/api/inhouse/portal/requests/{req['id']}/decide", json={"action": "reject"}).status_code == 400
    r = client.post(f"/api/inhouse/portal/requests/{req['id']}/decide", json={"action": "reject", "text": "Vi køber den"})
    assert r.json()["status"] == "rejected"

    login(client)
    second = ask(client)
    assert client.post(f"/api/inhouse/portal/requests/{second['id']}/decide", json={"action": "approve"}).status_code == 403
    assert client.post(f"/api/inhouse/portal/requests/{second['id']}/decide", json={"action": "cancel"}).json()["status"] == "cancelled"


def test_design_request_visit_prototype_and_final_print(client):
    d = dept(client)
    person(client, department_id=d["id"])
    pid = add_sim(client)
    f = upload(client)
    login(client)
    assert client.post("/api/inhouse/portal/requests",
                       data={"data": json.dumps({"title": "Holder", "kind": "design"})}).status_code == 400
    req = ask(client, title="Holder til scanner", kind="design", location="Lager, port 3", qty=4,
              description="Scanneren falder ned fra truck")
    assert req["kind"] == "design" and req["status"] == "new"

    rid = req["id"]
    r = client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "visit", "visit_kind": "visit", "at": "2030-01-02T10:00"})
    assert r.json()["status"] == "visit" and r.json()["visit_at"] == "2030-01-02T10:00"
    client.post(f"/api/inhouse/requests/{rid}/buy", json={"text": "M5 skruer", "qty": 8})
    client.post(f"/api/inhouse/requests/{rid}/files", files=[("files", ("maal.pdf", b"%PDF"))], data={"internal": "true"})
    assert client.get("/api/inhouse/shopping").json()[0]["text"] == "M5 skruer"
    mine = client.get(f"/api/inhouse/portal/requests/{rid}").json()
    assert mine["attachments"] == [] and mine["buy"][0]["text"] == "M5 skruer"

    r = client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "prototype", "file_id": f["id"]})
    assert r.status_code == 200, r.text
    until(lambda: printer(client, pid)["needs"] == "clear_plate")
    until(lambda: client.get(f"/api/inhouse/requests/{rid}").json()["status"] == "prototype")
    client.post(f"/api/printers/{pid}/clear-plate")

    assert client.post(f"/api/inhouse/portal/requests/{rid}/decide", json={"action": "changes"}).status_code == 400
    r = client.post(f"/api/inhouse/portal/requests/{rid}/decide", json={"action": "changes", "text": "2 mm bredere"}).json()
    assert r["status"] == "designing"
    client.app.state.inhouse.db.execute("UPDATE inhouse_requests SET status = 'prototype' WHERE id = ?", (rid,))
    r = client.post(f"/api/inhouse/portal/requests/{rid}/decide", json={"action": "fits"}).json()
    assert r["status"] == "prototype" and r["events"][-1]["text"].startswith("It fits")

    # Final: all 4 pieces through the queue, then saved as a spare part for next time.
    r = client.post(f"/api/inhouse/requests/{rid}/decide", json={"action": "approve"}).json()
    assert r["status"] in ("queued", "printing")
    assert client.get(f"/api/queue/items?tag=inhouse:{rid}").json()[0]["copies"] == 4
    part = client.post(f"/api/inhouse/requests/{rid}/save-part").json()
    assert part["name"] == "Holder til scanner" and part["file"]["id"] == f["id"]


def test_invite_signup_and_qr_scan(client):
    d = dept(client)
    p = client.post("/api/inhouse/people", json={"name": "Nye", "login": "nye@firma.dk", "department_id": d["id"]}).json()
    assert p["invite"] and not p["has_password"]
    client.cookies.clear()
    assert client.get(f"/api/inhouse/portal/invite/{p['invite']}").json()["name"] == "Nye"
    me = client.post("/api/inhouse/portal/invite", json={"token": p["invite"], "password": "nyadgang1"}).json()
    assert me["name"] == "Nye"
    assert client.post("/api/inhouse/portal/invite", json={"token": p["invite"], "password": "x" * 8}).status_code == 404

    # With the code rule: self sign-up only with the code, and in at once.
    client.cookies.clear()
    client.put("/api/inhouse/settings", json={"signup_code": "fabrik42", "signup": "code"})
    body = {"code": "forkert", "name": "Sus", "login": "sus@firma.dk", "password": "sussus12", "department_id": d["id"]}
    assert client.post("/api/inhouse/portal/signup", json=body).status_code == 403
    assert client.get("/api/inhouse/portal/info").json()["signup_mode"] == "code"
    assert client.post("/api/inhouse/portal/signup", json={**body, "code": "Fabrik42"}).status_code == 201
    req = ask(client)
    token = client.get(f"/api/inhouse/requests/{req['id']}").json()["token"]
    scan = client.get(f"/api/inhouse/portal/scan/{token}").json()
    assert scan["title"] == "Beslag" and "token" not in scan
    again = client.post(f"/api/inhouse/portal/scan/{token}/again").json()
    assert again["ref"] == "#2" and again["title"] == "Beslag"


def test_switching_profiles_keeps_everything(client):
    dept(client)
    client.post("/api/inhouse/requests", json={"title": "Skilt", "requester": "Ring fra Bo"})
    client.put("/api/settings", json={"profile": "business", "modules.business": True})
    client.put("/api/settings", json={"profile": "inhouse"})
    reqs = client.get("/api/inhouse/requests").json()
    assert reqs[0]["requester"] == "Ring fra Bo" and client.get("/api/inhouse/departments").json()


def test_portal_closed_when_module_off(client):
    client.put("/api/settings", json={"modules.inhouse": False})
    assert client.post("/api/inhouse/portal/login", json={"login": "x", "password": "y"}).status_code == 404
    assert not client.get("/api/inhouse/portal/info").json()["enabled"]


def test_misprint_by_hand_prints_again_and_counts_as_waste(client):
    pid = add_sim(client)
    f = upload(client)
    req = client.post("/api/inhouse/requests", json={"title": "Krog", "qty": 1, "file_id": f["id"]}).json()
    client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "approve"})
    until(lambda: client.get(f"/api/inhouse/requests/{req['id']}").json()["status"] == "printed")
    client.post(f"/api/printers/{pid}/clear-plate")
    r = client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "misprint", "qty": 1, "text": "Warped"}).json()
    assert r["status"] in ("queued", "printing") and r["failed_qty"] == 1 and r["done_qty"] == 0
    assert any(e["kind"] == "misprint" and e["text"] == "Warped" for e in r["events"])
    until(lambda: client.get(f"/api/inhouse/requests/{req['id']}").json()["status"] == "printed")
    u = client.get("/api/inhouse/usage").json()["total"]
    assert u["parts"] == 1 and u["waste_g"] > 0


def test_failed_print_is_a_misprint_and_goes_back_in_the_queue(client):
    client.put("/api/queue/settings", json={"max_failures": 5})
    pid = add_sim(client, fail_rate=1000)
    f = upload(client)
    req = client.post("/api/inhouse/requests", json={"title": "Krog", "qty": 1, "file_id": f["id"]}).json()
    client.post(f"/api/inhouse/requests/{req['id']}/decide", json={"action": "approve"})
    until(lambda: printer(client, pid)["needs"] == "failed")
    r = until(lambda: (x := client.get(f"/api/inhouse/requests/{req['id']}").json())["failed_qty"] == 1 and x)
    assert r["status"] in ("queued", "printing") and any(e["kind"] == "misprint" for e in r["events"])


def test_print_my_file_and_fun_extras(client):
    d = dept(client)
    person(client, department_id=d["id"])
    login(client)
    assert client.post("/api/inhouse/portal/requests", data={"data": json.dumps({"title": "Nisse", "kind": "file"})}).status_code == 400
    bad = client.post("/api/inhouse/portal/requests", data={"data": json.dumps({"title": "Nisse", "kind": "file", "link": "javascript:x"})})
    assert bad.status_code == 400
    r = ask(client, title="Julenisse", kind="file", link="https://makerworld.com/en/models/123", personal=True, qty=3,
            priority="urgent", colour="Rød")
    assert r["personal"] and r["priority"] == "low" and r["status"] == "new" and r["colour"] == "Rød"
    assert client.post("/api/inhouse/portal/requests", data={"data": json.dumps(
        {"title": "x", "kind": "file", "link": "https://a.b", "personal": True, "qty": 50})}).status_code == 400
    r2 = ask(client, title="Brik", kind="file", files=[("files", ("brik.stl", b"solid"))])
    assert r2["attachments"][0]["filename"] == "brik.stl"
    client.put("/api/inhouse/settings", json={"personal_allowed": False, "personal_label": "Julehygge"})
    info = client.get("/api/inhouse/portal/info").json()
    assert not info["personal_allowed"] and info["personal_label"] == "Julehygge"
    assert client.post("/api/inhouse/portal/requests", data={"data": json.dumps(
        {"title": "x", "kind": "file", "link": "https://a.b", "personal": True})}).status_code == 403
    client.post(f"/api/inhouse/requests/{r['id']}/decide", json={"action": "ready", "grams": 40, "minutes": 60})
    u = client.get("/api/inhouse/usage").json()
    assert u["total"]["personal_g"] == 40 and u["codes"] == []
    assert "Julehygge" in client.get("/api/inhouse/usage.csv").text


def test_sign_up_waits_for_the_print_room(client):
    d = dept(client)
    sent = []

    class Mail:
        configured = True

        async def send(self, to, subject, body):
            sent.append((to, subject, body))
            return True
    client.app.state.mail = Mail()
    info = client.get("/api/inhouse/portal/info").json()
    assert info["signup"] and info["signup_mode"] == "approve"   # new installs: anyone asks, the print room approves
    body = {"name": "Sus Hansen", "login": "Sus@Firma.dk", "password": "sussus12", "department_id": d["id"],
            "note": "Holdere til lageret"}
    assert client.post("/api/inhouse/portal/signup", json={**body, "login": "sus"}).status_code == 400  # needs an e-mail
    r = client.post("/api/inhouse/portal/signup", json=body)
    assert r.status_code == 202 and r.json()["pending"]
    assert "pf_request" not in r.cookies
    again = client.post("/api/inhouse/portal/signup", json=body)
    assert again.status_code == 409
    # Can't log in yet, with a clear message.
    r = client.post("/api/inhouse/portal/login", json={"login": "sus@firma.dk", "password": "sussus12"})
    assert r.status_code == 403 and "waiting" in r.json()["detail"]
    # The print room sees it waiting, with a count for the badge.
    assert client.get("/api/inhouse/overview").json()["counts"]["accounts"] == 1
    p = next(x for x in client.get("/api/inhouse/people").json() if x["login"] == "sus@firma.dk")
    assert p["approval"] == "pending" and p["email"] == "sus@firma.dk" and p["signup_note"] == "Holdere til lageret"
    assert client.get("/api/inhouse/departments").json()[0]["people"] == 0   # pending people don't count yet
    r = client.post(f"/api/inhouse/people/{p['id']}/approve", json={"role": "approver"})
    assert r.status_code == 200 and r.json()["approval"] == "approved" and r.json()["role"] == "approver"
    assert r.json()["department_id"] == d["id"]
    assert client.get("/api/inhouse/overview").json()["counts"]["accounts"] == 0
    assert sent and sent[0][0] == "sus@firma.dk" and "/request" in sent[0][2]
    me = login(client, "sus@firma.dk", "sussus12")
    assert me["name"] == "Sus Hansen"


def test_sign_up_rejected_and_domains(client):
    client.put("/api/inhouse/settings", json={"signup_domains": "@firma.dk, Fabrik.com"})
    st = client.get("/api/inhouse/settings").json()
    assert st["signup_domains"] == "firma.dk, fabrik.com"
    assert client.put("/api/inhouse/settings", json={"signup_domains": "not a domain"}).status_code == 400
    # A work e-mail on an allowed domain is in at once (subdomains too).
    r = client.post("/api/inhouse/portal/signup", json={"name": "Bo", "login": "bo@lager.firma.dk", "password": "bobobo12"})
    assert r.status_code == 201 and r.json()["name"] == "Bo"
    client.cookies.clear()
    r = client.post("/api/inhouse/portal/signup", json={"name": "Ukendt", "login": "x@gmail.com", "password": "xxxxxx12"})
    assert r.status_code == 202
    pid = next(x["id"] for x in client.get("/api/inhouse/people").json() if x["login"] == "x@gmail.com")
    assert client.post(f"/api/inhouse/people/{pid}/reject", json={"text": "Kun ansatte"}).json()["approval"] == "rejected"
    r = client.post("/api/inhouse/portal/login", json={"login": "x@gmail.com", "password": "xxxxxx12"})
    assert r.status_code == 403 and "did not approve" in r.json()["detail"]
    assert client.post("/api/inhouse/portal/signup", json={"name": "U", "login": "x@gmail.com", "password": "xxxxxx12"}).status_code == 409
    # Invite only: sign-up is closed.
    client.put("/api/inhouse/settings", json={"signup": "invite"})
    assert not client.get("/api/inhouse/portal/info").json()["signup"]
    assert client.post("/api/inhouse/portal/signup", json={"name": "N", "login": "n@firma.dk", "password": "nnnnnn12"}).status_code == 403
    # The code rule needs a code.
    assert client.put("/api/inhouse/settings", json={"signup": "code"}).status_code == 400


def test_new_account_notifies_the_print_room(client):
    seen = []
    notify = client.app.state.notify
    orig = notify.notify
    notify.notify = lambda event, title, body, pid=None: seen.append((event, title, body))
    try:
        client.post("/api/inhouse/portal/signup", json={"name": "Kim", "login": "kim@ude.dk", "password": "kimkim12"})
    finally:
        notify.notify = orig
    assert seen and seen[0][0] == "inhouse_signup" and "Kim" in seen[0][1] and "kim@ude.dk" in seen[0][2]
