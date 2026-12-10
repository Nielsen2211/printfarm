"""Windows installs update themselves: download the newest Setup.exe, check its SHA-256, run it silently."""
import hashlib
import io
import json
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.main import create_app
from app.system import updater as upd
from app.system.updater import RESULT_FILE, UpdateError, Updater, version_tuple

NEW = ".".join(str(n) for n in (*version_tuple(__version__)[:-1], version_tuple(__version__)[-1] + 1))
SETUP = b"MZ" + b"\0" * 1000 + b"spoolmill"
SHA = hashlib.sha256(SETUP).hexdigest()
DL = f"https://github.com/Nielsen2211/printfarm/releases/download/v{NEW}/"


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def release(digest=True, setup=True, sidecar=False, url=None):
    assets = []
    if setup:
        a = {"name": f"Spoolmill-Setup-{NEW}.exe", "browser_download_url": url or DL + f"Spoolmill-Setup-{NEW}.exe",
             "size": len(SETUP), "state": "uploaded"}
        if digest:
            a["digest"] = "sha256:" + SHA
        assets.append(a)
    if sidecar:
        assets.append({"name": f"Spoolmill-Setup-{NEW}.exe.sha256", "state": "uploaded",
                       "browser_download_url": DL + f"Spoolmill-Setup-{NEW}.exe.sha256"})
    assets.append({"name": f"spoolmill-pi-{NEW}.img.xz", "browser_download_url": DL + "x", "size": 9})
    return {"tag_name": f"v{NEW}", "html_url": "https://github.com/x", "body": "- Selvopdatering\n", "assets": assets}


def fake_net(rel, setup=SETUP, sidecar_text=None):
    calls = []

    def urlopen(req, timeout=None):
        url = req.full_url
        calls.append(url)
        if "api.github.com" in url:
            return Resp(json.dumps(rel).encode())
        if url.endswith(".sha256"):
            return Resp((sidecar_text or f"{SHA}  Spoolmill-Setup-{NEW}.exe").encode())
        if url.endswith(".exe"):
            return Resp(setup)
        raise AssertionError(url)
    urlopen.calls = calls
    return urlopen


def make(tmp_path, rel, **kw):
    u = Updater(tmp_path, root=tmp_path / "app" / "printfarm", kind="windows")
    u.urlopen = fake_net(rel, **kw)
    u.launched = []
    u.launch = lambda p: u.launched.append(p)
    return u


def backup():
    return {"name": "spoolmill-20261210-030000-before-update.zip"}


def test_check_finds_the_installer_and_its_digest(tmp_path):
    u = make(tmp_path, release())
    info = u.check_release()
    assert info["available"] and not info["blocked"]
    assert info["installer"]["sha256"] == SHA and info["installer"]["name"] == f"Spoolmill-Setup-{NEW}.exe"
    assert u.current()["one_click"]


def test_release_without_installer_yet_is_blocked(tmp_path):
    info = make(tmp_path, release(setup=False)).check_release()
    assert info["available"] and info["blocked"] and info["installer"] is None


def test_update_downloads_checks_and_starts_the_installer(tmp_path):
    u = make(tmp_path, release())
    steps = []
    res = u.update(backup, lambda s: steps.append(s.get("step")))
    assert res["state"] == "restarting" and res["installer"] and res["to"] == NEW
    assert [s for s in ("backup", "download", "checksum", "install") if s in steps] == ["backup", "download", "checksum", "install"]
    setup = tmp_path / "updates" / f"Spoolmill-Setup-{NEW}.exe"
    assert u.launched == [setup] and setup.read_bytes() == SETUP
    st = u.load_state()["pending"]
    assert st["to"] == NEW and st["from"] == __version__ and st["backup"].endswith("before-update.zip")


def test_sha256_file_is_used_when_github_has_no_digest(tmp_path):
    u = make(tmp_path, release(digest=False, sidecar=True))
    u.update(backup)
    assert any(c.endswith(".sha256") for c in u.urlopen.calls) and u.launched


def test_wrong_checksum_is_not_run(tmp_path):
    u = make(tmp_path, release(), setup=b"MZ" + b"evil" * 254 + b"\0" * 3)
    with pytest.raises(UpdateError):
        u.update(backup)
    assert not u.launched and u.status["state"] == "failed" and u.status["step"] == "download"


def test_tampered_installer_is_deleted(tmp_path):
    bad = b"MZ" + b"x" * (len(SETUP) - 2)
    u = make(tmp_path, release(), setup=bad)
    with pytest.raises(UpdateError):
        u.update(backup)
    assert not u.launched and u.status["step"] == "checksum"
    assert not (tmp_path / "updates" / f"Spoolmill-Setup-{NEW}.exe").exists()
    assert not u.load_state().get("pending")


def test_no_checksum_at_all_is_refused(tmp_path):
    u = make(tmp_path, release(digest=False))
    with pytest.raises(UpdateError):
        u.update(backup)
    assert not u.launched


def test_installer_from_elsewhere_is_refused(tmp_path):
    u = make(tmp_path, release(url="https://evil.example/Spoolmill-Setup.exe"))
    with pytest.raises(UpdateError):
        u.update(backup)
    assert not u.launched


def test_failed_launch_clears_pending(tmp_path):
    u = make(tmp_path, release())

    def boom(p):
        raise UpdateError("no powershell")
    u.launch = boom
    with pytest.raises(UpdateError):
        u.update(backup)
    assert not u.load_state().get("pending")


def test_launch_needs_update_ps1(tmp_path):
    u = Updater(tmp_path, root=tmp_path / "app" / "printfarm", kind="windows")
    with pytest.raises(UpdateError):
        u._launch_installer(tmp_path / "Setup.exe")


def test_next_start_after_a_good_install(tmp_path):
    u = Updater(tmp_path, kind="windows")
    (tmp_path / "updates").mkdir()
    u.save_state(pending={"from": "0.5.0", "to": __version__, "at": time.time(), "backup": "b.zip"})
    u.finish_pending()
    st = u.load_state()
    assert not st.get("pending") and st["previous_version"] == "0.5.0" and st["updated_at"]
    assert u.status["state"] == "idle" and not (tmp_path / "updates").exists()


def test_next_start_after_a_failed_install(tmp_path):
    u = Updater(tmp_path, kind="windows")
    u.save_state(pending={"from": __version__, "to": NEW, "at": time.time()})
    (tmp_path / RESULT_FILE).write_text(json.dumps({"ok": False, "code": 5}))
    u.finish_pending()
    assert u.status["state"] == "failed" and "5" in u.status["error"]
    assert not u.load_state().get("pending") and not (tmp_path / RESULT_FILE).exists()


def test_installer_still_running_changes_nothing(tmp_path):
    u = Updater(tmp_path, kind="windows")
    u.save_state(pending={"from": __version__, "to": NEW, "at": time.time()})
    u.finish_pending()
    assert u.load_state().get("pending") and u.status["state"] == "idle"
    u.save_state(pending={"from": __version__, "to": NEW, "at": time.time() - upd.PENDING_GIVE_UP_S - 5})
    u.finish_pending()
    assert u.status["state"] == "failed"


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.restarts = []
        svc = app.state.system
        svc.restart = lambda: c.restarts.append(time.time())
        svc.updater = make(tmp_path, release())
        yield c


def wait(pred, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    raise AssertionError("timeout")


def test_update_now_through_api(client):
    svc = client.app.state.system
    assert client.get("/api/system/notice").json()["one_click"]
    assert client.post("/api/system/update/check").json()["available"]
    assert client.post("/api/system/update").status_code == 202
    wait(lambda: client.get("/api/system/update").json()["state"] == "restarting")
    assert svc.updater.launched
    time.sleep(1.5)
    assert not client.restarts   # the installer stops and starts Spoolmill, not Spoolmill itself
    kinds = [b["kind"] for b in client.get("/api/system/backups").json()]
    assert kinds == ["before-update"]


def test_install_by_itself_only_at_night(client):
    svc = client.app.state.system
    svc.updater.check_release()
    assert not svc.auto_update(datetime(2026, 12, 10, 3, 0))     # off by default
    client.put("/api/system/settings", json={"auto_update": True})
    assert not svc.auto_update(datetime(2026, 12, 10, 14, 0))    # daytime
    started = []
    svc.start_update = lambda auto=False: started.append(auto)
    assert svc.auto_update(datetime(2026, 12, 10, 3, 0)) and started == [True]
    svc.updater.save_state(auto_failed=svc._update_key(svc.updater.last_check))
    assert not svc.auto_update(datetime(2026, 12, 10, 3, 30))    # this version failed at night before
