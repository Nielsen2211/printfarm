"""More people with their own login and a role: owner, operator, view only (app/auth/roles.py)."""
import pytest
from fastapi.testclient import TestClient

from app.auth.roles import OPERATOR_WRITES, allowed
from app.main import create_app

PW = "korrekt hest batteri"


@pytest.fixture()
def owner(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        r = c.post("/api/auth/password", json={"new": PW, "username": "Rasmus"})
        assert r.status_code == 200, r.text
        yield c


def login(app, username, password=PW):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def add(owner, name, role, pw="hemmelig kode 1"):
    r = owner.post("/api/auth/users", json={"username": name, "password": pw, "role": role})
    assert r.status_code == 201, r.text
    return r.json()


def sim(owner, name="P1S"):
    r = owner.post("/api/printers", json={"name": name, "kind": "simulator", "config": {"speed": 1000, "initial": "finished"}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_nothing_changes_until_someone_is_added(owner):
    st = owner.get("/api/auth/status").json()
    assert st["role"] == "owner" and st["people"] == 0 and st["is_main_owner"] is True
    assert owner.get("/api/auth/users").json()["users"] == []
    assert owner.put("/api/settings", json={"farm_name": "Hjemme"}).status_code == 200


def test_cannot_add_people_without_a_login(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        r = c.post("/api/auth/users", json={"username": "Bo", "password": "hemmelig kode 1", "role": "viewer"})
        assert r.status_code == 400 and "login" in r.json()["detail"]


def test_owner_needs_a_username_first(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        c.post("/api/auth/password", json={"new": PW})
        r = c.post("/api/auth/users", json={"username": "Bo", "password": "hemmelig kode 1", "role": "viewer"})
        assert r.status_code == 400 and "username" in r.json()["detail"]


def test_usernames_are_unique_without_case(owner):
    add(owner, "Bo", "viewer")
    for name in ("bo", "RASMUS"):
        r = owner.post("/api/auth/users", json={"username": name, "password": "hemmelig kode 1", "role": "viewer"})
        assert r.status_code == 400, name
    assert owner.post("/api/auth/users", json={"username": "Ida", "password": "kort", "role": "viewer"}).status_code == 400
    assert owner.post("/api/auth/users", json={"username": "Ida", "password": "hemmelig kode 1", "role": "boss"}).status_code == 400
    # the owner can't take a username someone else has
    r = owner.post("/api/auth/username", json={"username": "BO", "current": PW})
    assert r.status_code == 400


def test_viewer_can_look_but_not_touch(owner):
    pid = sim(owner)
    add(owner, "Bo", "viewer")
    bo = login(owner.app, "bo", "hemmelig kode 1")
    st = bo.get("/api/auth/status").json()
    assert st["role"] == "viewer" and st["username"] == "Bo" and "people" not in st
    assert bo.get("/api/printers").status_code == 200
    assert bo.get("/api/queue/items").status_code == 200
    with bo.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
    r = bo.post(f"/api/printers/{pid}/clear-plate")
    assert r.status_code == 403 and r.json()["detail"] == "Your login can't do this. Ask the owner."
    for method, path in (("put", "/api/settings"), ("delete", f"/api/printers/{pid}"), ("post", "/api/auth/users"),
                         ("post", "/api/auth/username"), ("post", "/api/auth/password/remove")):
        assert bo.request(method.upper(), path, json={}).status_code == 403, path
    for path in ("/api/auth/users", "/api/system/backups", "/api/notify/channels", "/api/apikeys", "/api/auth/remote"):
        assert bo.get(path).status_code == 403, path


def test_operator_runs_prints_but_not_settings(owner):
    pid = sim(owner)
    add(owner, "Ole", "operator")
    ole = login(owner.app, "Ole", "hemmelig kode 1")
    r = ole.post(f"/api/printers/{pid}/clear-plate")
    assert r.status_code == 200, r.text
    assert ole.put("/api/settings", json={"farm_name": "x"}).status_code == 403
    assert ole.put(f"/api/printers/{pid}", json={"name": "x", "kind": "simulator"}).status_code == 403
    assert ole.put("/api/queue/settings", json={}).status_code == 403
    assert ole.get("/api/auth/users").status_code == 403


def test_extra_owner_can_do_everything(owner):
    add(owner, "Mette", "owner")
    mette = login(owner.app, "Mette", "hemmelig kode 1")
    assert mette.put("/api/settings", json={"farm_name": "Værksted"}).status_code == 200
    assert mette.get("/api/auth/users").status_code == 200
    me = next(u for u in mette.get("/api/auth/users").json()["users"] if u["username"] == "Mette")
    assert mette.put(f"/api/auth/users/{me['id']}", json={"role": "viewer"}).status_code == 400
    assert mette.delete(f"/api/auth/users/{me['id']}").status_code == 400


def test_role_change_works_at_once_and_removal_logs_out(owner):
    pid = sim(owner)
    u = add(owner, "Bo", "viewer")
    bo = login(owner.app, "Bo", "hemmelig kode 1")
    assert bo.post(f"/api/printers/{pid}/clear-plate").status_code == 403
    assert owner.put(f"/api/auth/users/{u['id']}", json={"role": "operator"}).status_code == 200
    assert bo.post(f"/api/printers/{pid}/clear-plate").status_code == 200
    assert owner.delete(f"/api/auth/users/{u['id']}").status_code == 204
    assert bo.get("/api/printers").status_code == 401
    assert TestClient(owner.app).post("/api/auth/login", json={"username": "Bo", "password": "hemmelig kode 1"}).status_code == 401


def test_new_password_from_owner_logs_them_out(owner):
    u = add(owner, "Bo", "viewer")
    bo = login(owner.app, "Bo", "hemmelig kode 1")
    assert owner.put(f"/api/auth/users/{u['id']}", json={"password": "ny hemmelig kode"}).status_code == 200
    assert bo.get("/api/printers").status_code == 401
    login(owner.app, "Bo", "ny hemmelig kode")


def test_people_change_their_own_password_and_see_only_their_devices(owner):
    add(owner, "Bo", "viewer")
    bo = login(owner.app, "Bo", "hemmelig kode 1")
    bo2 = login(owner.app, "Bo", "hemmelig kode 1")
    assert len(bo.get("/api/auth/sessions").json()) == 2          # only Bo's two devices
    assert len(owner.get("/api/auth/sessions").json()) == 3       # the owner sees everyone's
    r = bo.post("/api/auth/password", json={"new": "endnu en kode", "current": "forkert"})
    assert r.status_code == 403
    r = bo.post("/api/auth/password", json={"new": "endnu en kode", "current": "hemmelig kode 1"})
    assert r.status_code == 200, r.text
    assert bo.get("/api/printers").status_code == 200
    assert bo2.get("/api/printers").status_code == 401             # Bo's other device logs in again
    assert owner.get("/api/printers").status_code == 200           # the owner stays logged in
    login(owner.app, "Bo", "endnu en kode")
    # the owner's own password still belongs to the owner
    assert TestClient(owner.app).post("/api/auth/login", json={"username": "Rasmus", "password": PW}).status_code == 200


def test_viewer_cannot_log_out_the_owners_devices(owner):
    add(owner, "Bo", "viewer")
    bo = login(owner.app, "Bo", "hemmelig kode 1")
    owner_sid = owner.get("/api/auth/status").json()["session_id"]
    bo.delete(f"/api/auth/sessions/{owner_sid}")
    bo.post("/api/auth/sessions/revoke-others")
    assert owner.get("/api/printers").status_code == 200


def test_login_cannot_be_turned_off_while_others_exist(owner):
    u = add(owner, "Bo", "viewer")
    r = owner.post("/api/auth/password/remove", json={"current": PW})
    assert r.status_code == 409
    owner.delete(f"/api/auth/users/{u['id']}")
    assert owner.post("/api/auth/password/remove", json={"current": PW}).status_code == 200


def test_owner_password_change_keeps_other_people_logged_in(owner):
    add(owner, "Bo", "viewer")
    bo = login(owner.app, "Bo", "hemmelig kode 1")
    r = owner.post("/api/auth/password", json={"new": "ny ejer kode", "current": PW})
    assert r.status_code == 200
    assert bo.get("/api/printers").status_code == 200


def test_rules():
    assert allowed("owner", "DELETE", "/api/printers/1")
    assert allowed("viewer", "GET", "/api/printers")
    assert not allowed("viewer", "POST", "/api/printers/1/pause")
    assert allowed("operator", "POST", "/api/printers/1/pause")
    assert allowed("operator", "POST", "/api/queue/items/3/start")
    assert not allowed("operator", "POST", "/api/printers/1/rename")
    assert not allowed("operator", "PUT", "/api/queue/settings")
    assert not allowed("operator", "GET", "/api/system/backups/x.zip")
    assert allowed("operator", "GET", "/api/discovered")
    assert not allowed("hacker", "GET", "/api/printers")
    assert all(p.pattern.startswith("^/api/") for p in OPERATOR_WRITES)
