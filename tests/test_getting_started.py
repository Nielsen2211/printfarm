"""Getting started checklist, spoolmill.local (mDNS) and the port fallback."""
import asyncio
import socket
import time

import pytest
from fastapi.testclient import TestClient

from app.localname.names import candidates, clean_name, first_free_port, url_for, valid_name
from app.localname.service import LocalName
from app.main import create_app

PHONE = {"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1"}
DESKTOP = {"user-agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/140 Safari/537.36"}


@pytest.fixture()
def app_client(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        yield app, c


def steps(c, headers=DESKTOP):
    st = c.get("/api/gettingstarted", headers=headers).json()
    return st, {s["id"]: s["done"] for s in st["steps"]}


def add_real_printer(app) -> int:
    # an offline Klipper printer stands in for a real one (no network needed)
    return app.state.db.add_printer("Voron", "moonraker", "", 0, "", {"host": "127.0.0.1", "port": 1})


def test_checklist_ticks_itself(app_client):
    app, c = app_client
    c.put("/api/settings", json={"modules.filament": True})
    st, done = steps(c)
    assert list(done) == ["printer", "filament", "print", "phone"]
    assert not any(done.values()) and not st["complete"] and not st["hidden"]
    assert [(o["id"], o["done"]) for o in st["optional"]] == [("remote", False), ("notify", False)]

    # demo printers do not count as your printer
    assert c.post("/api/demo", json={"count": 1}).status_code == 201
    st, done = steps(c)
    assert not done["printer"] and st["demo"]

    pid = add_real_printer(app)
    st, done = steps(c)
    assert done["printer"] and not st["demo"]

    assert c.post("/api/filament/spools", json={"material": "PLA", "color_name": "Black"}).status_code in (200, 201)
    assert steps(c)[1]["filament"]

    db = app.state.db
    db.execute("INSERT INTO print_jobs (printer_id, name, started_at, ended_at, outcome) VALUES (?, 'benchy', ?, ?, 'failed')",
               (pid, time.time() - 60, time.time()))
    assert not steps(c)[1]["print"]  # a failed print is not your first print yet
    db.execute("INSERT INTO print_jobs (printer_id, name, started_at, ended_at, outcome) VALUES (?, 'benchy', ?, ?, 'success')",
               (pid, time.time() - 60, time.time()))
    assert steps(c)[1]["print"]

    # opening the dashboard on a phone ticks the last step
    st, done = steps(c, PHONE)
    assert done["phone"] and st["complete"]

    # done stays done, also when the printer is removed again
    c.delete(f"/api/printers/{pid}")
    assert steps(c)[0]["complete"]


def test_filament_step_only_with_module_and_manual_steps(app_client):
    app, c = app_client
    c.put("/api/settings", json={"modules.filament": False})
    assert list(steps(c)[1]) == ["printer", "print", "phone"]
    st = c.put("/api/gettingstarted/steps/phone", json={"done": True}).json()
    assert {s["id"]: s["done"] for s in st["steps"]}["phone"]
    st = c.put("/api/gettingstarted/steps/phone", json={"done": False}).json()
    assert not {s["id"]: s["done"] for s in st["steps"]}["phone"]
    assert c.put("/api/gettingstarted/steps/nope", json={"done": True}).status_code == 404
    assert c.put("/api/gettingstarted/hidden", json={"done": True}).json()["hidden"]


def test_local_name_helpers():
    assert clean_name("Spoolmill Værksted") == "spoolmill-vaerksted"
    assert clean_name("spoolmill.local") == "spoolmill"
    assert clean_name("  --!!--  ") == ""
    assert valid_name("spoolmill") and valid_name("pf-2") and not valid_name("-x") and not valid_name("a_b")
    assert list(candidates("spoolmill", 2)) == ["spoolmill", "spoolmill-2", "spoolmill-3"]
    assert url_for("spoolmill.local", 80) == "http://spoolmill.local"
    assert url_for("spoolmill.local", 8080) == "http://spoolmill.local:8080"
    assert url_for("spoolmill.local", 443, "https") == "https://spoolmill.local"


def test_first_free_port_skips_a_taken_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        taken = s.getsockname()[1]
        with socket.socket() as f:
            f.bind(("127.0.0.1", 0))
            free = f.getsockname()[1]
        assert first_free_port("127.0.0.1", [taken, free]) == free


class FakeMdns:
    """Pretends to be the network: `others` maps host names to addresses other devices already answer with."""

    def __init__(self, others=None):
        self.others = others or {}
        self.registered = None
        self.alias = None
        self.updated = []
        self.closed = False

    async def lookup(self, host):
        return self.others.get(host, [])

    async def register(self, name, addrs, port):
        self.registered = (name, addrs, port)
        return {"name": name}

    async def register_alias(self, name, addrs, port):
        self.alias = (name, addrs, port)
        return {"name": name, "alias": True}

    async def update(self, info, addrs, port):
        self.updated.append(addrs)
        return info

    async def close(self):
        self.closed = True


def _svc(tmp_path, backend, port=80, addrs=("192.168.1.20",)):
    from app.db import Database
    return LocalName(Database(tmp_path / "t.db"), lambda: port, addresses=lambda: list(addrs), backend=backend)


def test_local_name_keeps_the_old_printfarm_name(tmp_path, monkeypatch):
    """Spoolmill was called PrintFarm before: printfarm.local keeps working, unless another device has it."""
    monkeypatch.delenv("SPOOLMILL_NO_MDNS", raising=False)

    async def run():
        fake = FakeMdns()
        svc = _svc(tmp_path, fake)
        await svc.start()
        assert svc.state()["host"] == "spoolmill.local"
        assert fake.alias == ("printfarm", ["192.168.1.20"], 80)  # legacy-name
        await svc.stop()

        fake2 = FakeMdns({"printfarm.local.": ["192.168.1.99"]})  # legacy-name: another device uses the old name
        svc2 = _svc(tmp_path, fake2)
        await svc2.start()
        assert svc2.state()["host"] == "spoolmill.local" and fake2.alias is None
        await svc2.stop()

    asyncio.run(run())


def test_local_name_publishes_and_avoids_taken_names(tmp_path, monkeypatch):
    monkeypatch.delenv("SPOOLMILL_NO_MDNS", raising=False)

    async def run():
        fake = FakeMdns({"spoolmill.local.": ["192.168.1.99"]})  # another Spoolmill on the network
        svc = _svc(tmp_path, fake)
        await svc.start()
        st = svc.state()
        assert st["status"] == "on" and st["host"] == "spoolmill-2.local" and st["taken"]
        assert st["url"] == "http://spoolmill-2.local"
        assert fake.registered == ("spoolmill-2", ["192.168.1.20"], 80)
        await svc.stop()
        assert fake.closed and svc.state()["status"] == "off"

        # the name answered with our own address (avahi on this machine) is fine to use
        fake2 = FakeMdns({"spoolmill.local.": ["192.168.1.20"]})
        svc2 = _svc(tmp_path, fake2, port=8080)
        await svc2.start()
        assert svc2.state()["url"] == "http://spoolmill.local:8080" and not svc2.state()["taken"]
        await svc2.stop()

        # turned off in settings: nothing is published
        svc3 = _svc(tmp_path, FakeMdns())
        svc3.prefs.update({"enabled": False})
        await svc3.start()
        assert svc3.state()["status"] == "off" and svc3.state()["url"] is None

        # no network address: fails softly
        svc4 = _svc(tmp_path, FakeMdns(), addrs=())
        svc4.prefs.update({"enabled": True})
        await svc4.start()
        assert svc4.state()["status"] == "failed"
    asyncio.run(run())


def test_local_name_api(app_client):
    app, c = app_client
    st = c.get("/api/localname").json()
    assert st["enabled"] and st["name"] == "spoolmill" and st["status"] == "off"  # SPOOLMILL_NO_MDNS in tests
    assert c.put("/api/localname", json={"enabled": True, "name": "Værksted"}).json()["name"] == "vaerksted"
    assert c.put("/api/localname", json={"enabled": True, "name": "!!!"}).status_code == 400


def test_optional_extras_do_not_block_complete(app_client):
    app, c = app_client
    app.state.db.execute("INSERT INTO notify_channels (kind, name, config, created_at) VALUES ('push', 'Phone', '{}', 0)")
    st, _ = steps(c)
    assert {o["id"]: o["done"] for o in st["optional"]} == {"remote": False, "notify": True}
    for s in ("printer", "filament", "print", "phone"):
        c.put(f"/api/gettingstarted/steps/{s}", json={"done": True})
    assert c.get("/api/gettingstarted").json()["complete"] is True   # remote access is still optional
