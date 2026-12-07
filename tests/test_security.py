"""Encrypted secrets, the open API with API keys, HTTPS settings and data retention."""
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.adapters import ADAPTERS, simulator
from app.auth import tls as tls_mod
from app.db import PRINTER_SECRETS, Database
from app.main import create_app
from app.manager import MASK
from app.vault import KEY_FILE, Vault, VaultError, is_encrypted
from tests.queue_samples import bambu_gcode


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    a = create_app(tmp_path)
    a.state.system.restart = lambda: None
    return a


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


def raw_config(tmp_path, table="printers"):
    con = sqlite3.connect(tmp_path / "printfarm.db")
    return [json.loads(r[0]) for r in con.execute(f"SELECT config FROM {table} ORDER BY id")]


# ---------------------------------------------------------------- vault
def test_vault_round_trip_and_tamper(tmp_path):
    v = Vault.for_data_dir(tmp_path)
    assert (tmp_path / KEY_FILE).stat().st_mode & 0o077 == 0
    enc = v.encrypt("12345678")
    assert is_encrypted(enc) and "12345678" not in enc and enc != v.encrypt("12345678")
    assert v.decrypt(enc) == "12345678"
    assert v.decrypt("plain") == "plain"
    assert Vault.for_data_dir(tmp_path).decrypt(enc) == "12345678"  # same key file
    with pytest.raises(VaultError):
        Vault.ephemeral().decrypt(enc)
    with pytest.raises(VaultError):
        v.decrypt(enc[:-3] + ("A" if enc[-3] != "A" else "B") + enc[-2:])


def test_every_adapter_secret_is_encrypted():
    for kind, cls in ADAPTERS.items():
        assert set(cls.secret_keys) <= PRINTER_SECRETS, kind


def test_printer_codes_are_encrypted_on_disk(client, tmp_path):
    r = client.post("/api/printers", json={"name": "B", "kind": "bambu",
                                           "config": {"host": "10.0.0.9", "serial": "S", "access_code": "12345678"}})
    pid = r.json()["id"]
    assert r.json()["config"]["access_code"] == MASK
    stored = raw_config(tmp_path)[0]
    assert stored["host"] == "10.0.0.9" and is_encrypted(stored["access_code"])
    assert client.app.state.db.get_printer(pid)["config"]["access_code"] == "12345678"
    # saving the form with the masked value keeps the code
    client.put(f"/api/printers/{pid}", json={"name": "B2", "kind": "bambu",
                                             "config": {"host": "10.0.0.9", "serial": "S", "access_code": MASK}})
    assert client.app.state.db.get_printer(pid)["config"]["access_code"] == "12345678"
    assert client.get("/api/auth/secrets").json() == {"encrypted": True, "stored": 1, "unreadable": 0,
                                                       "key_file": str(tmp_path / KEY_FILE)}


def test_old_plain_codes_are_encrypted_at_start_and_lost_key_is_reported(tmp_path):
    db = Database(tmp_path / "printfarm.db")
    db.conn.execute("INSERT INTO printers (name, kind, config, created_at) VALUES ('P', 'prusalink', ?, 0)",
                    (json.dumps({"host": "h", "password": "pw"}),))
    db.conn.close()
    db = Database(tmp_path / "printfarm.db")
    assert is_encrypted(raw_config(tmp_path)[0]["password"])
    assert db.list_printers()[0]["config"]["password"] == "pw"
    db.conn.close()
    (tmp_path / KEY_FILE).unlink()  # e.g. restored on a new computer without the key
    db = Database(tmp_path / "printfarm.db")
    assert db.list_printers()[0]["config"]["password"] == ""
    assert db.secrets_status()["unreadable"] == 1


def test_notification_tokens_are_encrypted(client, tmp_path):
    r = client.post("/api/notify/channels", json={"kind": "telegram", "name": "T",
                                                  "config": {"bot_token": "123:abc", "chat_id": "42"}})
    assert r.status_code in (200, 201), r.text
    stored = raw_config(tmp_path, "notify_channels")[0]
    assert is_encrypted(stored["bot_token"]) and stored["chat_id"] == "42"
    svc = client.app.state.notify
    assert svc.get_channel(r.json()["id"], raw=True)["config"]["bot_token"] == "123:abc"
    assert svc.list_channels()[0]["config"]["bot_token"] == MASK


def test_password_hash_is_not_in_settings(client):
    client.post("/api/auth/password", json={"new": "hemmelig-kode"})
    s = client.get("/api/settings").json()
    assert not [k for k in s if k.startswith("auth.")]
    client.put("/api/settings", json={"auth.password": "x", "https.mode": "files"})
    assert client.app.state.tls.prefs.get("mode") == "off"
    assert client.app.state.auth.verify("hemmelig-kode")


# ---------------------------------------------------------------- open API
def key(client, scope="read", name="Shop"):
    r = client.post("/api/apikeys", json={"name": name, "scope": scope})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['key']}"}


def test_api_needs_a_valid_key(client):
    assert client.get("/api/v1/printers").status_code == 401
    assert client.get("/api/v1/printers", headers={"Authorization": "Bearer pf_nope"}).status_code == 401
    h = key(client)
    assert client.get("/api/v1", headers=h).json()["key"] == {"name": "Shop", "scope": "read"}
    assert client.get("/api/v1/printers", headers={"X-API-Key": h["Authorization"][7:]}).status_code == 200
    assert client.get("/api/v1/openapi.json").json()["info"]["title"] == "Spoolmill API"
    listed = client.get("/api/apikeys").json()
    assert listed[0]["last_used_at"] and "key" not in listed[0] and "key_hash" not in listed[0]
    client.delete(f"/api/apikeys/{listed[0]['id']}")
    assert client.get("/api/v1", headers=h).status_code == 401


def test_api_works_with_login_on_and_cookie_does_not_open_v1(client):
    h = key(client)
    client.post("/api/auth/password", json={"new": "hemmelig-kode"})
    assert client.get("/api/v1/printers", headers=h).status_code == 200
    assert client.get("/api/v1/printers").status_code == 401  # logged-in cookie is not an API key
    client.cookies.clear()
    assert client.get("/api/printers", headers=h).status_code == 401  # a key does not open the app's own API


def test_read_key_cannot_change_things(client):
    pid = client.post("/api/printers", json={"name": "S", "kind": "simulator", "config": {"speed": 3600}}).json()["id"]
    h = key(client, "read")
    r = client.post(f"/api/v1/printers/{pid}/pause", headers=h)
    assert r.status_code == 403
    assert client.post("/api/v1/queue", headers=h, json={"file_id": 1}).status_code == 403


def test_printers_and_csv(client):
    client.post("/api/printers", json={"name": "Bambu i stuen", "kind": "simulator", "group": "Stue",
                                       "config": {"speed": 60, "initial": "printing", "job_name": "Krog"}})
    h = key(client)
    time.sleep(0.3)
    p = client.get("/api/v1/printers", headers=h).json()[0]
    assert p["name"] == "Bambu i stuen" and p["placement"] == "Stue" and p["status"] == "printing" and p["job"] == "Krog"
    assert "config" not in p
    csv = client.get("/api/v1/printers?format=csv", headers=h)
    assert csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0].startswith("id,name,placement") and "Bambu i stuen" in csv.text


def test_upload_and_queue_with_reference(client):
    h = key(client, "write")
    r = client.post("/api/v1/files", headers=h, files={"file": ("krog.gcode", bambu_gcode(time="1h 0m 0s"))},
                    data={"copies": "2", "reference": "order-7"})
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["queued"]["copies"] == 2 and f["queued"]["reference"] == "order-7"
    r = client.post("/api/v1/queue", headers=h, json={"file_id": f["id"], "copies": 3, "reference": "order-8"})
    assert r.status_code == 201 and r.json()["reference"] == "order-8"
    assert [i["reference"] for i in client.get("/api/v1/queue?reference=order-8", headers=h).json()] == ["order-8"]
    assert client.post("/api/v1/queue", headers=h, json={"file_id": 999}).status_code == 400
    assert client.delete(f"/api/v1/queue/{r.json()['id']}", headers=h).status_code == 204


def test_orders_by_sku_and_no_duplicates(client):
    h = key(client, "write")
    assert client.get("/api/v1/orders", headers=h).status_code == 404  # business module off
    client.put("/api/business/settings", json={"enabled": True})
    client.post("/api/business/products", json={"name": "Krog 4-pak", "sku": "HOOK-4", "price": 49})
    body = {"number": "1001", "channel": "Webshop", "customer": "Anna", "lines": [{"sku": "HOOK-4", "qty": 2}]}
    r = client.post("/api/v1/orders", headers=h, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["created"] and r.json()["units"] == 2 and r.json()["total"] == 98
    again = client.post("/api/v1/orders", headers=h, json=body)
    assert again.status_code == 200 and not again.json()["created"] and again.json()["id"] == r.json()["id"]
    assert client.get("/api/v1/orders/1001", headers=h).json()["customer"] == "Anna"
    bad = client.post("/api/v1/orders", headers=h, json={"lines": [{"sku": "NOPE", "qty": 1}]})
    assert bad.status_code == 400 and "NOPE" in bad.json()["detail"]


# ---------------------------------------------------------------- HTTPS
def test_https_self_signed_and_files(client, tmp_path):
    st = client.get("/api/https").json()
    assert st["mode"] == "off" and not st["active"]
    if not st["openssl"]:
        pytest.skip("openssl not installed")
    r = client.put("/api/https", json={"mode": "self-signed", "port": 18443})
    assert r.status_code == 200, r.text
    assert r.json()["cert"]["self_signed"] and r.json()["url"].startswith("https://")
    tls = client.app.state.tls
    assert tls.self_key.parent.name == ".tls" and tls.self_key.stat().st_mode & 0o077 == 0
    cfg = tls.server_config()
    assert cfg and cfg.port == 18443
    bad = client.put("/api/https", json={"mode": "files", "cert_file": str(tmp_path / "no.crt"), "key_file": "x"})
    assert bad.status_code == 400
    ok = client.put("/api/https", json={"mode": "files", "cert_file": str(tls.self_cert), "key_file": str(tls.self_key)})
    assert ok.status_code == 200
    wrong = client.put("/api/https", json={"mode": "files", "cert_file": str(tls.self_cert),
                                           "key_file": str(tmp_path / "printfarm.db")})
    assert wrong.status_code == 400


def test_bad_certificate_falls_back_to_http(app, tmp_path):
    app.state.tls.prefs.update({"mode": "files", "cert_file": str(tmp_path / "gone.crt"), "key_file": "gone.key"})
    assert app.state.tls.server_config() is None and app.state.tls.problem


def test_http_redirects_to_https_except_this_computer(app):
    app.state.tls.active = tls_mod.ServerTls(8443, "c", "k")
    with TestClient(app, base_url="http://192.168.1.5:8080") as c:
        c.app.state.tls.active = tls_mod.ServerTls(8443, "c", "k")
        # TestClient connects as "testclient"; pretend another device
        r = c.get("/api/info?x=1", follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == "https://192.168.1.5:8443/api/info?x=1"
    app.state.tls.prefs.update({"redirect": False})
    with TestClient(app, base_url="http://192.168.1.5:8080") as c:
        c.app.state.tls.active = tls_mod.ServerTls(8443, "c", "k")
        assert c.get("/api/info", follow_redirects=False).status_code == 200


# ---------------------------------------------------------------- retention
def test_retention_deletes_old_data_but_keeps_maintenance_hours(client):
    db = client.app.state.db
    pid = client.post("/api/printers", json={"name": "S", "kind": "simulator", "config": {"speed": 3600}}).json()["id"]
    now = time.time()
    day = 86400
    old = db.execute("INSERT INTO print_jobs (printer_id, name, started_at, ended_at, outcome) VALUES (?,?,?,?,?)",
                     (pid, "old", now - 400 * day, now - 400 * day + 7200, "success"))
    db.execute("INSERT INTO print_jobs (printer_id, name, started_at, ended_at, outcome) VALUES (?,?,?,?,?)",
               (pid, "recent", now - 10 * day, now - 10 * day + 3600, "success"))
    db.execute("INSERT INTO notify_log (at, event, title, body, ok) VALUES (?,?,?,?,1)", (now - 200 * day, "x", "t", "b"))
    maint = client.app.state.maintenance
    hours_before = maint.usage(pid)["hours_total"]
    # a task last done 500 days ago needs the old print: it is kept
    db.execute("UPDATE maint_tasks SET last_done_at = ? WHERE printer_id = ?", (now - 500 * day, pid))
    if not db.one("SELECT 1 AS x FROM maint_tasks WHERE printer_id = ?", (pid,)):
        db.execute("INSERT INTO maint_tasks (printer_id, name, every_hours, last_done_at, created_at) VALUES (?,?,?,?,?)",
                   (pid, "Grease", 100, now - 500 * day, now))
    r = client.put("/api/retention", json={"history_days": 365, "notify_days": 90})
    assert r.status_code == 200, r.text
    assert r.json()["would_delete"]["prints"] == 0 and r.json()["would_delete"]["notifications"] == 1
    db.execute("UPDATE maint_tasks SET last_done_at = ? WHERE printer_id = ?", (now - 5 * day, pid))
    assert client.post("/api/retention/preview", json={}).json()["prints"] == 1
    res = client.post("/api/retention/run").json()["result"]
    assert res["prints"] == 1 and res["notifications"] == 1
    assert not db.one("SELECT 1 AS x FROM print_jobs WHERE id = ?", (old,))
    assert db.one("SELECT COUNT(*) AS n FROM print_jobs WHERE printer_id = ?", (pid,))["n"] == 1
    maint._cache.clear()
    assert abs(maint.usage(pid)["hours_total"] - hours_before) < 0.01  # the 2 deleted hours moved to the offset
    assert client.put("/api/retention", json={"history_days": 12}).status_code == 400


def test_retention_files_and_queue(client):
    h = key(client, "write")
    lib, db = client.app.state.library, client.app.state.db
    old = client.post("/api/v1/files", headers=h, files={"file": ("a.gcode", bambu_gcode(time="1h 0m 0s"))}).json()["id"]
    queued = client.post("/api/v1/files", headers=h, files={"file": ("b.gcode", bambu_gcode(time="2h 0m 0s"))},
                         data={"copies": "1"}).json()["id"]
    long_ago = time.time() - 400 * 86400
    db.execute("UPDATE library_files SET created_at = ?", (long_ago,))
    client.put("/api/queue/settings", json={"auto": False})
    res = client.put("/api/retention", json={"files_days": 365}).json()
    assert res["would_delete"]["files"] == 1
    client.post("/api/retention/run")
    assert lib.get(old) is None and lib.get(queued) is not None
    assert not (lib.root / "files" / str(old)).exists()
