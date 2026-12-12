"""Gridfinity generator: choices -> OpenSCAD settings, finding/installing OpenSCAD, making and saving parts.

OpenSCAD itself is replaced by a small script that writes a cube, except in ``test_live_openscad``, which runs
the real thing when ``SPOOLMILL_OPENSCAD`` points at it (CI installs it, see .github/workflows/tests.yml).
"""
import asyncio
import hashlib
import io
import os
import stat
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.gridfinity import engine as E
from app.gridfinity import params as P
from app.main import create_app

FAKE = r'''
import struct, sys
a = sys.argv[1:]
if "--version" in a:
    sys.stderr.write("OpenSCAD version VERSION\n"); sys.exit(0)
if "--help" in a:
    sys.stderr.write("--backend arg  3D rendering backend\n--export-format arg binstl asciistl\n"); sys.exit(0)
log = open(sys.argv[0] + ".log", "a"); log.write(" ".join(a) + "\n"); log.close()
if any("SLOW" in x or x == "gridx=7" for x in a):     # a slow model, for stopping a run half way
    import time; time.sleep(30)
if any("gridx=9" in x for x in a):
    print("ERROR: Assertion 'nope' failed in file bins.scad, line 1"); sys.exit(1)
out = a[a.index("-o") + 1]
with open(out, "wb") as f:
    f.write(b"x" * 80 + struct.pack("<I", 1) + b"\0" * 50)
'''


def fake_openscad(folder: Path, version="2026.12.05") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "fake_openscad.py"
    script.write_text(FAKE.replace("VERSION", version))
    if os.name == "nt":
        exe = folder / "openscad.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe = folder / "openscad"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return exe


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setenv("PATH", str(tmp_path / "nopath"))
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        yield app, c, tmp_path


def wait(c, jid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/gridfinity/jobs/{jid}").json()
        if j["state"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("still running")


# ---------------------------------------------------------------- choices
def test_bin_choices_become_numbers_only():
    p = P.clean("bin", {"width": 3, "depth": "2", "height": 6.0, "div_x": 2, "holes": "magnets"})
    d = P.defines("bin", p)
    assert d["gridx"] == "3" and d["gridy"] == "2" and d["gridz"] == "6" and d["divx"] == "2"
    assert d["magnet_holes"] == "true" and d["refined_holes"] == "false" and d["style_tab"] == "1"
    assert all(v in ("true", "false") or v.lstrip("-").isdigit() for v in d.values())
    assert P.file_name("bin", p) == "Gridfinity bin 3x2x6 2x1 rooms magnets.stl"
    assert P.size_mm("bin", p) == [126, 84, 46.4]


@pytest.mark.parametrize("bad", [{"width": 0}, {"width": 11}, {"height": 2.5}, {"width": "3;cube(1)"},
                                 {"tab": "x"}, {"scoop": "yes"}, {"width": True}])
def test_bad_choices_are_refused(bad):
    with pytest.raises(P.ParamError):
        P.clean("bin", bad)


def test_baseplate_fits_a_drawer():
    p = P.clean("baseplate", {"fit": True, "drawer_w": 300, "drawer_d": 200, "style": "weighted", "magnets": True})
    d = P.defines("baseplate", p)
    assert d["gridx"] == "0" and d["distancex"] == "300" and d["style_plate"] == "1" and d["enable_magnet"] == "true"
    assert P.file_name("baseplate", p) == "Gridfinity baseplate 300x200mm weighted magnets.stl"
    p = P.clean("baseplate", {"width": 4, "depth": 4})
    assert P.defines("baseplate", p)["gridx"] == "4" and P.file_name("baseplate", p) == "Gridfinity baseplate 4x4.stl"


def test_vendored_generator_is_there():
    for kind in ("bin", "baseplate"):
        text = P.scad_file(kind).read_text()
        for name in P.defines(kind, P.clean(kind, {})):
            assert f"\n{name} =" in text, name   # every -D we set is a customizer variable of the file
    assert "MIT License" in (P.VENDOR / "LICENSE").read_text()


# ---------------------------------------------------------------- finding and installing OpenSCAD
def test_snapshot_listing_picks_the_newest_for_each_computer():
    listing = """<a href="OpenSCAD-2026.12.01.ai1-x86_64.AppImage">x</a> <a href="OpenSCAD-2026.12.05.ai9-x86_64.AppImage">
      OpenSCAD-2026.12.05.ai9-aarch64.AppImage OpenSCAD-2026.11.30-x86-64.zip OpenSCAD-2026.12.04-x86-64.zip
      OpenSCAD-2026.12.04-x86-64-Installer.exe OpenSCAD-2026.12.03.dmg OpenSCAD-2026.12.05-x86_64.AppImage.sha256"""
    assert E.newest(listing, ("linux", "x86_64")) == "OpenSCAD-2026.12.05.ai9-x86_64.AppImage"
    assert E.newest(listing, ("linux", "aarch64")) is None     # no current ARM snapshot: the apt package instead
    assert E.newest(listing, ("windows", "x86_64")) == "OpenSCAD-2026.12.04-x86-64.zip"
    assert E.newest(listing, ("darwin", "any")) == "OpenSCAD-2026.12.03.dmg"
    assert E.newest(listing, ("linux", "riscv64")) is None
    assert E.parse_sha256("ABCDEF" * 10 + "abcd  file") == ("abcdef" * 10 + "abcd")


def test_old_openscad_on_the_computer_is_not_used(tmp_path, monkeypatch):
    fake_openscad(tmp_path / "bin", "2021.01")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    eng = E.Engine(tmp_path / "data")
    assert eng.find() is None
    assert eng.status()["too_old"] == "2021.01"
    fake_openscad(tmp_path / "new", "2026.12.05")
    monkeypatch.setenv("PATH", str(tmp_path / "new"))
    eng = E.Engine(tmp_path / "data")
    inst = eng.find()
    assert inst.kind == "path" and inst.version == "2026.12.05"
    assert eng.flags(inst) == ["--backend=manifold", "--export-format", "binstl"]


def test_install_checks_the_checksum_and_unpacks(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "system_key", lambda: ("windows", "x86_64"))
    monkeypatch.setenv("PATH", str(tmp_path / "nopath"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("openscad-2026.12.05/openscad.com", "MZ")
        z.writestr("openscad-2026.12.05/openscad.exe", "MZ")
    data = buf.getvalue()
    good = hashlib.sha256(data).hexdigest()
    sums = {"sha": good}

    def site(req: httpx.Request):
        p = req.url.path
        if p == "/snapshots/":
            return httpx.Response(200, text='<a href="OpenSCAD-2026.12.05-x86-64.zip">')
        if p.endswith(".zip.sha256"):
            return httpx.Response(200, text=f"{sums['sha']}  OpenSCAD-2026.12.05-x86-64.zip\n")
        if p.endswith(".zip"):
            return httpx.Response(200, content=data, headers={"content-length": str(len(data))})
        return httpx.Response(404)

    eng = E.Engine(tmp_path / "data")
    eng.version_of = lambda exe: "2026.12.05"
    eng.problem = lambda inst, fresh=False: ""
    sums["sha"] = "0" * 64
    with pytest.raises(E.OpenScadError):
        asyncio.run(eng.install(httpx.AsyncClient(transport=httpx.MockTransport(site))))
    assert "damaged" in eng.install_state["error"] and not eng.own_dir.exists()
    sums["sha"] = good
    asyncio.run(eng.install(httpx.AsyncClient(transport=httpx.MockTransport(site))))
    inst = eng.find(fresh=True)
    assert inst.kind == "own" and inst.version == "2026.12.05" and inst.exe.endswith("openscad.com")
    assert not eng.install_state["running"] and eng.install_state["step"] == "done"


# ---------------------------------------------------------------- the API
def test_page_says_openscad_is_missing(env):
    _, c, _ = env
    st = c.get("/api/gridfinity/status").json()
    assert st["installed"] is False and st["defaults"]["bin"]["width"] == 2
    r = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {}})
    assert r.status_code == 400 and "OpenSCAD" in r.json()["detail"]


def test_make_bin_then_save_and_queue(env):
    app, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    assert c.put("/api/gridfinity/path", json={"path": str(exe)}).json()["kind"] == "custom"
    r = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 2, "depth": 3, "height": 5}})
    assert r.status_code == 202
    job = wait(c, r.json()["id"])
    assert job["state"] == "done", job
    assert job["name"] == "Gridfinity bin 2x3x5.stl" and "path" not in job
    log = (tmp / "bin" / "fake_openscad.py.log").read_text()
    assert "-D gridx=2" in log and "--backend=manifold" in log and "gridfinity-rebuilt-bins.scad" in log
    stl = c.get(f"/api/gridfinity/jobs/{job['id']}/model.stl")
    assert stl.status_code == 200 and len(stl.content) == 134
    # the same part again is ready at once
    again = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 2, "depth": 3, "height": 5}}).json()
    assert again["state"] == "done"
    saved = c.post(f"/api/gridfinity/jobs/{job['id']}/save", json={"queue": True, "copies": 2})
    assert saved.status_code == 201, saved.text
    fid = saved.json()["file"]["id"]
    f = app.state.library.get(fid)
    assert f["folder"] == "Gridfinity" and "Gridfinity" in f["tags"]
    items = c.get("/api/queue/items").json()
    items = items.get("items", items) if isinstance(items, dict) else items
    assert any(i.get("file_id") == fid for i in items)


def test_a_failed_render_says_why_and_bad_choices_are_400(env):
    _, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})
    job = wait(c, c.post("/api/gridfinity/make", json={"kind": "baseplate", "params": {"width": 9}}).json()["id"])
    assert job["state"] == "failed" and "Assertion" in job["error"]
    r = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 40}}, headers={"Accept-Language": "da"})
    assert r.status_code == 400 and r.json()["detail"]
    assert c.post(f"/api/gridfinity/jobs/{job['id']}/save", json={}).status_code == 400
    assert c.post("/api/gridfinity/jobs/nope/save", json={}).status_code == 404


# ---------------------------------------------------------------- the real OpenSCAD (CI)
@pytest.mark.skipif(not os.environ.get("SPOOLMILL_OPENSCAD"), reason="set SPOOLMILL_OPENSCAD to a real OpenSCAD")
def test_live_openscad(tmp_path):
    eng = E.Engine(tmp_path / "data", lambda k, d=None: os.environ["SPOOLMILL_OPENSCAD"] if k == "gridfinity.openscad" else d)
    for kind, raw in (("bin", {"width": 2, "depth": 1, "height": 3, "div_x": 2, "holes": "magnets"}),
                      ("baseplate", {"width": 2, "depth": 2})):
        p = P.clean(kind, raw)
        out = tmp_path / f"{kind}.stl"
        t = time.time()
        asyncio.run(eng.render(P.scad_file(kind), P.defines(kind, p), out))
        print(kind, round(time.time() - t, 1), "s", out.stat().st_size, "bytes")
        assert out.stat().st_size > 10_000


def test_missing_library_names_the_package():
    msg = E.explain("openscad: error while loading shared libraries: libEGL.so.1: cannot open shared object file", 127)
    assert "libEGL.so.1" in msg and "sudo apt install libegl1" in msg



# ---------------------------------------------------------------- Linux: apt through the root helper, and clear errors
HELPER = r"""
import json, os, sys
cmd = sys.argv[1]
log = os.environ["FAKE_HELPER_LOG"]
open(log, "a").write(cmd + "\n")
if cmd == "openscad":
    if os.environ.get("FAKE_HELPER_OLD"):
        print(json.dumps({"error": "unknown_command", "detail": ""})); sys.exit(1)
    bindir = os.environ["FAKE_HELPER_BIN"]
    os.makedirs(bindir, exist_ok=True)
    exe = os.path.join(bindir, "openscad-nightly")
    open(exe, "w").write("#!/bin/sh\nexec \"%s\" \"%s\" \"$@\"\n" % (sys.executable, os.environ["FAKE_SCAD"]))
    os.chmod(exe, 0o755)
    print(json.dumps({"installed": True, "path": exe}))
"""


@pytest.mark.skipif(os.name == "nt", reason="shell scripts")
def test_linux_installs_the_apt_package_through_the_helper(tmp_path, monkeypatch):
    fake_openscad(tmp_path / "scad")
    helper = tmp_path / "helper.py"
    helper.write_text(HELPER)
    monkeypatch.setenv("SPOOLMILL_OSUPDATE_HELPER", str(helper))
    monkeypatch.setenv("FAKE_HELPER_LOG", str(tmp_path / "helper.log"))
    monkeypatch.setenv("FAKE_HELPER_BIN", str(tmp_path / "bin"))
    monkeypatch.setenv("FAKE_SCAD", str(tmp_path / "scad" / "fake_openscad.py"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(E, "system_key", lambda: ("linux", "aarch64"))
    eng = E.Engine(tmp_path / "data")
    asyncio.run(eng.install())
    inst = eng.find()
    assert inst.kind == "path" and inst.exe.endswith("openscad-nightly") and eng.status()["problem"] == ""
    assert (tmp_path / "helper.log").read_text() == "openscad\n"
    # an old helper (before this command) on ARM: say exactly what to run
    monkeypatch.setenv("FAKE_HELPER_OLD", "1")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    eng = E.Engine(tmp_path / "data2")
    with pytest.raises(E.OpenScadError) as e:
        asyncio.run(eng.install())
    assert "install.sh" in str(e.value) and "sudo" in str(e.value)


@pytest.mark.skipif(os.name == "nt", reason="shell scripts")
def test_an_openscad_that_cant_start_says_why_before_making(env):
    _, c, tmp = env
    broken = tmp / "broken" / "openscad"
    broken.parent.mkdir()
    broken.write_text("#!/bin/sh\necho 'openscad: error while loading shared libraries: libharfbuzz.so.0: "
                      "cannot open shared object file: No such file or directory' >&2\nexit 127\n")
    broken.chmod(0o755)
    c.put("/api/gridfinity/path", json={"path": str(broken)})
    st = c.get("/api/gridfinity/status").json()
    assert st["installed"] and "libharfbuzz.so.0" in st["problem"]
    r = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {}})
    job = wait(c, r.json()["id"]) if r.status_code == 202 else r.json()
    assert "libharfbuzz.so.0" in (job.get("error") or job.get("detail"))


def test_exit_127_is_never_just_a_number():
    assert "kode" not in E.explain("", 127) and "127" not in E.explain("", 127)
    msg = E.explain("nice: '/x/AppRun': No such file or directory", 127)
    assert "can't start" in msg and "/x/AppRun" in msg
    assert "Some warning" in E.explain("ECHO: 1\nSome warning\nECHO: 2", 1)


@pytest.mark.skipif(os.name == "nt", reason="the fake AppRun is a shell script")
def test_own_openscad_runs_when_the_data_folder_is_relative(tmp_path, monkeypatch):
    """0.5.4: with the default data folder "data" the own OpenSCAD's path was relative, and OpenSCAD runs in the
    model's folder, so it was "No such file or directory". The path must be absolute."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "nopath"))
    eng = E.Engine(Path("data"))
    root = eng.own_dir / "squashfs-root"
    fake_openscad(root)
    (root / "openscad").rename(root / "AppRun")
    (eng.own_dir / "installed.json").write_text('{"exe": "squashfs-root/AppRun", "appdir": "squashfs-root", "version": "2026.12.05"}')
    inst = eng.find(fresh=True)
    assert inst.kind == "own" and Path(inst.exe).is_absolute()
    model = tmp_path / "work" / "bin.scad"
    model.parent.mkdir()
    model.write_text("cube(1);")
    asyncio.run(eng.render(model, {"gridx": "2"}, model.with_suffix(".stl")))
    assert model.with_suffix(".stl").stat().st_size > 100


def test_live_preview_replaces_a_part_still_being_made(env):
    _, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})
    slow = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 7}}).json()
    assert slow["state"] == "running"
    assert c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 2}}).status_code == 400
    new = c.post("/api/gridfinity/make", json={"kind": "bin", "params": {"width": 2}, "replace": True})
    assert new.status_code == 202, new.text
    assert c.get(f"/api/gridfinity/jobs/{slow['id']}").json()["state"] == "cancelled"
    assert wait(c, new.json()["id"])["state"] == "done"
    assert c.get(f"/api/gridfinity/jobs/{slow['id']}").json()["state"] == "cancelled"
