"""Backup, restore and one-click update."""
import io
import json
import os
import subprocess
import sqlite3
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.db import MIGRATIONS
from app.main import create_app
from app.system.backup import PENDING_DIR, BackupError, BackupStore, apply_pending_restore, data_files
from app.system.updater import LoginNeeded, UpdateError, Updater, install_kind


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.restarts = []
        app.state.system.restart = lambda: c.restarts.append(time.time())
        yield c


def add_printer(client, name):
    r = client.post("/api/printers", json={"name": name, "kind": "simulator", "config": {"speed": 3600}})
    assert r.status_code == 201
    return r.json()["id"]


def wait(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    raise AssertionError("timeout")


# ---- backups -----------------------------------------------------------

def test_backup_contains_database_and_files(client, tmp_path):
    add_printer(client, "Bambu i stuen")
    (tmp_path / "library").mkdir(exist_ok=True)
    (tmp_path / "library" / "krog.gcode").write_text("G28\n")
    r = client.post("/api/system/backups", json={})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["kind"] == "manual" and b["counts"]["printers"] == 1 and b["includes_files"]

    listed = client.get("/api/system/backups").json()
    assert [x["name"] for x in listed] == [b["name"]]

    r = client.get(f"/api/system/backups/{b['name']}")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
        assert "manifest.json" in names and "printfarm.db" in names
        assert "files/library/krog.gcode" in names
        assert not any(n.startswith("files/backups") for n in names)
        m = json.loads(zf.read("manifest.json"))
        assert m["app"] == "spoolmill" and m["schema"] == len(MIGRATIONS)

    ov = client.get("/api/system").json()
    assert ov["backup_count"] == 1 and ov["last_backup"]["name"] == b["name"]

    assert client.delete(f"/api/system/backups/{b['name']}").status_code == 204
    assert client.get("/api/system/backups").json() == []


def test_backup_without_files(client, tmp_path):
    (tmp_path / "library").mkdir(exist_ok=True)
    (tmp_path / "library" / "big.3mf").write_bytes(b"x" * 100)
    b = client.post("/api/system/backups", json={"include_files": False}).json()
    with zipfile.ZipFile(tmp_path / "backups" / b["name"]) as zf:
        assert not any(n.startswith("files/") for n in zf.namelist())


def test_bad_names_and_uploads_are_refused(client):
    assert client.get("/api/system/backups/..%2Fprintfarm.db").status_code == 404
    assert client.get("/api/system/backups/nope.zip").status_code == 404
    r = client.post("/api/system/backups/upload", files={"file": ("x.zip", b"not a zip")})
    assert r.status_code == 400 and "zip" in r.json()["detail"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    r = client.post("/api/system/backups/upload", files={"file": ("x.zip", buf.getvalue())})
    assert r.status_code == 400 and "not a Spoolmill backup" in r.json()["detail"]


def test_messages_follow_the_browser_language(client):
    r = client.post("/api/system/backups/upload", files={"file": ("x.zip", b"nope")}, headers={"X-Lang": "da"})
    assert r.status_code == 400 and "gyldig zip-fil" in r.json()["detail"]


def test_restore_puts_old_data_back_after_restart(client, tmp_path):
    add_printer(client, "Gammel")
    (tmp_path / "library").mkdir(exist_ok=True)
    (tmp_path / "library" / "gammel.gcode").write_text("old")
    b = client.post("/api/system/backups", json={}).json()
    add_printer(client, "Ny")
    (tmp_path / "library" / "ny.gcode").write_text("new")

    r = client.post(f"/api/system/backups/{b['name']}/restore")
    assert r.status_code == 200, r.text
    assert r.json()["restarting"]
    assert (tmp_path / PENDING_DIR / "printfarm.db").is_file()
    wait(lambda: client.restarts)
    kinds = [x["kind"] for x in client.get("/api/system/backups").json()]
    assert "before-restore" in kinds


def test_restore_applied_on_next_start(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        app.state.system.restart = lambda: None
        add_printer(c, "Gammel")
        (tmp_path / "library").mkdir(exist_ok=True)
        (tmp_path / "library" / "gammel.gcode").write_text("old")
        b = c.post("/api/system/backups", json={}).json()
        add_printer(c, "Ny")
        (tmp_path / "library" / "ny.gcode").write_text("new")
        assert c.post(f"/api/system/backups/{b['name']}/restore").status_code == 200
    app.state.db.conn.close()

    app2 = create_app(tmp_path)  # what the restart does
    with TestClient(app2) as c2:
        assert [p["name"] for p in c2.get("/api/printers").json()] == ["Gammel"]
        assert (tmp_path / "library" / "gammel.gcode").exists()
        assert not (tmp_path / "library" / "ny.gcode").exists()
        assert not (tmp_path / PENDING_DIR).exists()
        ov = c2.get("/api/system").json()
        assert ov["restored"]["name"] == b["name"]
        # the safety copy taken before the restore still has both printers
        kinds = {x["kind"]: x for x in c2.get("/api/system/backups").json()}
        assert kinds["before-restore"]["counts"]["printers"] == 2
    # the "restored" note is shown once
    app2.state.db.conn.close()
    with TestClient(create_app(tmp_path)) as c3:
        assert c3.get("/api/system").json()["restored"] is None


def test_upload_from_another_machine_then_restore(tmp_path):
    src = tmp_path / "old"
    with TestClient(create_app(src)) as c:
        add_printer(c, "Fra den gamle Pi")
        name = c.post("/api/system/backups", json={}).json()["name"]
        data = c.get(f"/api/system/backups/{name}").content
    dst = tmp_path / "new"
    app = create_app(dst)
    with TestClient(app) as c:
        app.state.system.restart = lambda: None
        r = c.post("/api/system/backups/upload", files={"file": ("backup.zip", data)})
        assert r.status_code == 201, r.text
        up = r.json()
        assert up["kind"] == "uploaded" and up["name"].endswith("-uploaded.zip")
        assert c.post(f"/api/system/backups/{up['name']}/restore").status_code == 200
    app.state.db.conn.close()
    with TestClient(create_app(dst)) as c:
        assert [p["name"] for p in c.get("/api/printers").json()] == ["Fra den gamle Pi"]


def test_backup_from_newer_version_is_refused(tmp_path):
    db = tmp_path / "printfarm.db"
    con = sqlite3.connect(db)
    con.executescript(f"CREATE TABLE printers (id INTEGER); PRAGMA user_version = {len(MIGRATIONS) + 5};")
    con.close()
    z = tmp_path / "newer.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"app": "printfarm", "version": "9.9.9"}))
        zf.write(db, "printfarm.db")
    store = BackupStore(tmp_path, None)
    with pytest.raises(BackupError, match="newer Spoolmill"):
        store.check(z)


def test_path_traversal_in_zip_is_refused(tmp_path):
    db = tmp_path / "x.db"
    sqlite3.connect(db).executescript("CREATE TABLE printers (id INTEGER);")
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"app": "printfarm"}))
        zf.write(db, "printfarm.db")
        zf.writestr("files/../../etc/x", "boom")
    with pytest.raises(BackupError, match="invalid file names"):
        BackupStore(tmp_path, None).check(z)


def test_pending_restore_without_database_is_ignored(tmp_path):
    (tmp_path / PENDING_DIR).mkdir()
    assert apply_pending_restore(tmp_path) is None
    assert not (tmp_path / PENDING_DIR).exists()


def test_data_files_skip_backups_and_database(tmp_path):
    for p in ["printfarm.db", "printfarm.db-wal", "backups/a.zip", "tmpabc/x", "library/a.gcode", "cams/x.jpg"]:
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text("x")
    assert [str(p) for p in data_files(tmp_path)] == ["cams/x.jpg", "library/a.gcode"]


# ---- automatic backups and settings ---------------------------------------

def test_nightly_backup_runs_once_a_day_and_prunes(client, tmp_path):
    import asyncio
    svc = client.app.state.system
    svc.prefs.update({"time": "03:30", "keep": 2})

    def run(dt):
        return client.portal.call(svc.nightly, dt)

    assert run(datetime(2026, 12, 1, 3, 0)) is None          # before the time
    assert run(datetime(2026, 12, 1, 3, 31))["kind"] == "auto"
    assert run(datetime(2026, 12, 1, 23, 0)) is None         # once a day
    for day in (2, 3, 4):
        time.sleep(1.01)  # backup names have second resolution
        assert run(datetime(2026, 12, day, 4, 0))
    autos = [b for b in client.get("/api/system/backups").json() if b["kind"] == "auto"]
    assert len(autos) == 2
    svc.prefs.update({"auto": False})
    assert run(datetime(2026, 12, 5, 4, 0)) is None


def test_settings_are_checked(client, tmp_path):
    r = client.put("/api/system/settings", json={"time": "25:00"})
    assert r.status_code == 400
    r = client.put("/api/system/settings", json={"time": "4:5", "keep": 999})
    assert r.json()["settings"]["time"] == "04:05" and r.json()["settings"]["keep"] == 365
    r = client.put("/api/system/settings", json={"copy_to": str(tmp_path / "nope")})
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]


def test_copy_to_usb_folder(client, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    assert client.put("/api/system/settings", json={"copy_to": str(usb)}).status_code == 200
    b = client.post("/api/system/backups", json={}).json()
    assert (usb / b["name"]).is_file()


# ---- one-click update -----------------------------------------------------

def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def repos(tmp_path):
    """A bare 'GitHub' repo, a developer clone that pushes, and the installed clone."""
    origin, dev, inst = tmp_path / "origin.git", tmp_path / "dev", tmp_path / "inst"
    git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", str(origin), str(dev))
    (dev / "app").mkdir()
    (dev / "app" / "__init__.py").write_text('__version__ = "1.0.0"\n')
    (dev / "app" / "main.py").write_text("OK = True\n")
    (dev / "requirements.txt").write_text("fastapi\n")
    git(dev, "add", ".")
    git(dev, "commit", "-m", "First version")
    git(dev, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(origin), str(inst))
    return origin, dev, inst


def push_change(dev, msg, files):
    for name, text in files.items():
        (dev / name).write_text(text)
    git(dev, "add", ".")
    git(dev, "commit", "-q", "-m", msg)
    git(dev, "push", "-q", "origin", "HEAD:main")


def test_update_check_lists_changes(repos, tmp_path):
    _, dev, inst = repos
    up = Updater(tmp_path, root=inst, kind="git")
    assert up.check()["available"] is False
    push_change(dev, "Backup og opdatering med ét klik", {"app/__init__.py": '__version__ = "1.1.0"\n'})
    info = up.check()
    assert info["available"] and info["behind"] == 1 and info["new_version"] == "1.1.0"
    assert info["changes"][0]["title"] == "Backup og opdatering med ét klik"
    assert info["blocked"] is None


def test_update_backs_up_then_updates_and_can_roll_back(repos, tmp_path):
    _, dev, inst = repos
    old = git(inst, "rev-parse", "HEAD")
    push_change(dev, "New feature", {"app/__init__.py": '__version__ = "1.1.0"\n', "requirements.txt": "fastapi\nhttpx\n"})
    up = Updater(tmp_path, root=inst, kind="git")
    pip_runs, backups, progress = [], [], []
    up.pip = lambda: pip_runs.append(1)
    res = up.update(lambda: backups.append(1) or {"name": "b.zip"}, progress.append)
    assert res["state"] == "restarting" and res["to"] == "1.1.0"
    assert backups == [1] and pip_runs == [1]          # requirements changed -> pip ran
    assert [p.get("step") for p in progress] == ["check", "backup", "download", "install", "verify", "restart"]
    assert git(inst, "rev-parse", "HEAD") != old
    st = up.load_state()
    assert st["previous"] == old and st["backup"] == "b.zip"

    up.rollback()
    assert git(inst, "rev-parse", "HEAD") == old
    assert pip_runs == [1, 1]                           # back to the old packages
    with pytest.raises(UpdateError):
        up.rollback()                                   # nothing more to go back to


def test_update_that_cannot_start_stays_on_old_version(repos, tmp_path):
    _, dev, inst = repos
    old = git(inst, "rev-parse", "HEAD")
    push_change(dev, "Broken", {"app/main.py": "import does_not_exist\n"})
    up = Updater(tmp_path, root=inst, kind="git")
    with pytest.raises(UpdateError, match="could not start"):
        up.update(lambda: {"name": "b.zip"})
    assert git(inst, "rev-parse", "HEAD") == old
    assert up.status["state"] == "failed"


def test_update_refuses_to_overwrite_local_changes(repos, tmp_path):
    _, dev, inst = repos
    push_change(dev, "Change", {"app/main.py": "OK = 2\n"})
    (inst / "app" / "main.py").write_text("OK = 'mine'\n")
    up = Updater(tmp_path, root=inst, kind="git")
    info = up.check()
    assert info["blocked"] and info["dirty"] == ["app/main.py"]
    with pytest.raises(UpdateError, match="changed on the server"):
        up.update(lambda: {"name": "b.zip"})
    assert (inst / "app" / "main.py").read_text() == "OK = 'mine'\n"


def test_update_explains_missing_login(tmp_path):
    msg = Updater._explain("fatal: could not read Username for 'https://github.com': terminal prompts disabled")
    assert isinstance(msg, LoginNeeded) and "private repository" in str(msg)


def test_github_login_is_saved_for_updates(repos, tmp_path, monkeypatch):
    _, dev, inst = repos
    monkeypatch.setenv("HOME", str(tmp_path))
    up = Updater(tmp_path, root=inst, kind="git")
    up.login_needed = True
    with pytest.raises(UpdateError):
        up.save_login("", "tok")
    with pytest.raises(UpdateError):
        up.save_login("me", "a\nb")
    up.save_login("me", "ghp_secret")
    assert "https://me:ghp_secret@github.com" in (tmp_path / ".git-credentials").read_text()
    assert git(inst, "config", "credential.helper") == "store"
    assert not up.login_needed and up.current()["login_needed"] is False


def test_packaged_installs_are_recognised(monkeypatch, tmp_path):
    for kind in ("package", "windows", "macos"):
        monkeypatch.setenv("SPOOLMILL_INSTALL", kind)
        assert install_kind(tmp_path) == kind
    monkeypatch.setenv("SPOOLMILL_INSTALL", "service")
    assert install_kind(tmp_path) == "manual"


def test_update_api_without_git_install(client):
    client.app.state.system.updater.kind = "docker"
    r = client.post("/api/system/update")
    assert r.status_code == 409
    ov = client.get("/api/system").json()
    assert ov["install"] == "docker" and ov["version"]


def test_update_through_api(client, repos, tmp_path):
    _, dev, inst = repos
    svc = client.app.state.system
    svc.updater = Updater(svc.data_dir, root=inst, kind="git")
    svc.updater.pip = lambda: None
    push_change(dev, "Ny ting", {"app/__init__.py": '__version__ = "2.0.0"\n'})
    r = client.post("/api/system/update/check")
    assert r.json()["available"]
    assert client.post("/api/system/update").status_code == 202
    wait(lambda: client.restarts, timeout=20)
    assert client.get("/api/system/update").json()["state"] == "restarting"
    kinds = [b["kind"] for b in client.get("/api/system/backups").json()]
    assert kinds == ["before-update"]
    ov = client.get("/api/system").json()
    assert ov["can_rollback"]


def test_backups_from_before_the_rename_still_count():
    """Spoolmill was called PrintFarm before: its backup files keep showing up and can be restored."""
    from app.system.backup import APPS, NAME_RE
    assert NAME_RE.match("spoolmill-20261207-101500-auto.zip")
    assert NAME_RE.match("printfarm-20261201-101500-auto.zip")  # legacy-name
    assert not NAME_RE.match("other-20261201-101500-auto.zip")
    assert "printfarm" in APPS and "spoolmill" in APPS  # legacy-name


def test_four_part_versions_compare_as_numbers():
    from app.system.updater import newer
    assert newer("v0.5.0.1", "0.5.0")
    assert newer("0.5.1", "0.5.0.1")
    assert newer("0.6.0", "0.5.0.1")
    assert not newer("v0.5.0", "0.5.0.1")
    assert not newer("v0.5.0.1", "0.5.0.1")
