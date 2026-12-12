"""Generators (labels, spool labels, swatches, calibration towers): choices -> OpenSCAD settings, making and saving,
and the per-section G-code changes of the towers after slicing.

OpenSCAD is the fake from test_gridfinity, except in ``test_live_generators``, which runs the real one when
``SPOOLMILL_OPENSCAD`` points at it (CI installs it, see .github/workflows/tests.yml).
"""
import asyncio
import hashlib
import os
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.generators import catalog as C
from app.generators import textfit, tune
from app.gridfinity import engine as E
from app.main import create_app
from app.slicer import engine as SE
from app.slicer.models import cube_stl
from tests.test_gridfinity import fake_openscad
from tests.test_queue_api import add_sim
from tests.test_slicer import FAKE as FAKE_ORCA


# ---------------------------------------------------------------- choices
def test_every_generator_builds_with_its_defaults():
    assert {"label", "spool-label", "swatch", "temp-tower", "retract-tower", "flow-tower"} <= set(C.REGISTRY)
    for g in C.REGISTRY.values():
        assert g.path.is_file(), g.path
        p = g.clean({})
        r = g.build(p) if g.id != "spool-label" else g.build(g.clean({"line1": "PLA"}))
        assert r["name"].endswith(".stl") and len(r["size"]) == 3
        for k, v in r["defines"].items():
            assert "\n" not in v and k.replace("_", "").isalnum()


def test_text_is_always_a_quoted_string():
    g = C.get("label")
    evil = 'x"; cube(1000); echo("'
    d = g.build(g.clean({"line1": evil}))["defines"]
    assert d["line1"] == '"x\\"; cube(1000); echo(\\""'
    assert C.q("a\\b") == '"a\\\\b"'
    # control characters are dropped, long text refused
    assert g.clean({"line1": "a\nb\x00c"})["line1"] == "abc"
    with pytest.raises(C.ParamError):
        g.clean({"line1": "x" * 41})


@pytest.mark.parametrize("gid,bad", [
    ("label", {"use": "rocket"}), ("label", {"use": "free", "width": 5}), ("label", {"line1": "", "line2": ""}),
    ("label", {"use": "free", "width": 30, "holes": "screws"}), ("label", {"rim": "yes"}),
    ("temp-tower", {"start": 220, "end": 220}), ("temp-tower", {"start": 150, "end": 300, "step": 5}),
    ("flow-tower", {"step": 0}), ("swatch", {"text_type": "neon"}), ("retract-tower", {"start": "lots"}),
])
def test_bad_choices_are_refused(gid, bad):
    g = C.get(gid)
    with pytest.raises(C.ParamError):
        g.build(g.clean(bad))


def test_text_shrinks_to_fit_the_label():
    assert textfit.width("HHHHHHHHHH", 10) == pytest.approx(96.3, abs=1)      # measured in OpenSCAD
    g = C.get("label")
    short = g.build(g.clean({"use": "shelf", "line1": "PLA"}))["defines"]
    long = g.build(g.clean({"use": "shelf", "line1": "Polymaker PolyTerra Charcoal"}))["defines"]
    assert float(long["size1"]) < float(short["size1"])
    lay = C.label_layout(C._label_params(g.clean({"use": "shelf"})), ["Polymaker PolyTerra Charcoal"])
    assert textfit.width("Polymaker PolyTerra Charcoal", lay["sizes"][0]) <= 60 - 2 * lay["side"]


def test_gridfinity_label_fits_the_bin_tab():
    g = C.get("label")
    r = g.build(g.clean({"use": "gridfinity", "units": 2, "line1": "M3"}))
    assert r["size"][:2] == [78, 11]


def test_tower_values_and_sections():
    assert C.tower_values(220, 190, 5) == [220, 215, 210, 205, 200, 195, 190]
    assert C.tower_values(0.4, 2.0, 0.2) == [0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0]
    g = C.get("temp-tower")
    p = g.clean({"start": 230, "end": 200, "step": 10})
    t = g.tune(p)
    assert t["values"] == [230, 220, 210, 200] and t["kind"] == "temp"
    assert g.build(p)["size"][2] == pytest.approx(0.801 + 4 * 8.001, abs=0.1)
    spec = tune.clean(t)
    assert tune.section_of(0.6, spec) is None
    assert tune.section_of(1.0, spec) == 0 and tune.section_of(8.8, spec) == 0
    assert tune.section_of(9.0, spec) == 1 and tune.section_of(40, spec) == 3


# ---------------------------------------------------------------- G-code per section
def layers(n, z0=0.2, h=0.2, body=("G1 X1 Y1 E.5", "G1 E-.8 F1800", "G1 X5 Y5 F9000", "G1 E.8 F1800")):
    out = ["; retraction_length = 0.8", "M83", "M104 S215"]
    for i in range(n):
        z = round(z0 + i * h, 2)
        out += [";LAYER_CHANGE", f";Z:{z:g}", ";HEIGHT:0.2", f"G1 Z{z:g}", *body]
        if i == 1:
            out.append("M104 S215 ; normal temperature from layer 2")
    return "\n".join(out)


SPEC = {"base": 0.8, "section": 1.0}


def test_temperature_changes_per_section():
    text = tune.apply_text(layers(16), {**SPEC, "kind": "temp", "values": [230, 220, 210]})
    lines = text.splitlines()
    sets = [l for l in lines if l.startswith("M104")]
    assert sets[0] == "M104 S215"                                    # start G-code untouched
    assert "M104 S215 ; normal temperature from layer 2" in lines    # base: the slicer's own
    marks = [l for l in lines if "Spoolmill tower" in l]
    assert [m.split()[1] for m in marks] == ["S230", "S220", "S210"]
    i = lines.index(";Z:1")
    assert lines[i + 1].startswith("M104 S230")


def test_flow_scales_extrusion_only_in_sections_relative():
    text = tune.apply_text(layers(12), {**SPEC, "kind": "flow", "values": [50, 200]})
    lines = text.splitlines()

    def extrusion_after(z):
        i = lines.index(f";Z:{z}")
        return next(l for l in lines[i:] if l.startswith("G1 X1 Y1"))
    assert extrusion_after(0.8) == "G1 X1 Y1 E.5"          # base: as sliced
    assert extrusion_after(1.2) == "G1 X1 Y1 E0.25"        # section 1: 50 %
    assert extrusion_after(2.2) == "G1 X1 Y1 E1"           # section 2: 200 %
    assert "G1 E-.8 F1800" in lines                         # retractions untouched


def test_flow_with_absolute_extrusion_keeps_positions_in_step():
    g = ["M82", "G92 E0", ";LAYER_CHANGE", ";Z:0.2", "G1 X1 E1", ";LAYER_CHANGE", ";Z:1", "G1 X2 E2", "G1 E1.2",
         "G1 E2", "G1 X3 E3", "G92 E0", "G1 X4 E1"]
    out = tune.apply_text("\n".join(g), {**SPEC, "kind": "flow", "values": [50]}).splitlines()
    moves = [l for l in out if l.startswith("G1")]
    assert moves == ["G1 X1 E1", "G1 X2 E1.5", "G1 E0.7", "G1 E1.5", "G1 X3 E2", "G1 X4 E0.5"]


def test_retraction_length_per_section_and_nothing_lost():
    text = tune.apply_text(layers(12), {**SPEC, "kind": "retract", "values": [0.4, 2.0]})
    lines = text.splitlines()

    def pulls_after(z):
        i = lines.index(f";Z:{z}")
        return [l for l in lines[i:i + 9] if l.startswith("G1 E")][:2]
    assert pulls_after(0.6) == ["G1 E-.8 F1800", "G1 E.8 F1800"]        # base: as sliced
    assert pulls_after(1) == ["G1 E-0.4 F1800", "G1 E0.4 F1800"]
    assert pulls_after(2) == ["G1 E-2 F1800", "G1 E2 F1800"]
    total = sum(float(l.split("E")[1].split()[0]) for l in lines if l.startswith("G1") and "E" in l
                and "X" not in l)
    assert total == pytest.approx(0)


def test_retraction_across_a_section_change_pushes_back_what_was_pulled():
    g = ["M83", ";Z:0.2", ";Z:1.6", "G1 E-.8", ";Z:1.9", ";Z:2.0", "G1 E.8"]
    out = tune.apply_text("\n".join(g), {**SPEC, "kind": "retract", "values": [1.0, 3.0]}).splitlines()
    assert "G1 E-1" in out and "G1 E1" in out


def test_tune_refuses_what_it_cant_do():
    with pytest.raises(tune.TuneError):
        tune.apply_text("M83\nG1 X1 E1\n", {**SPEC, "kind": "temp", "values": [200]})       # no layers
    with pytest.raises(tune.TuneError):
        tune.apply_text(layers(5).replace("; retraction_length = 0.8", "") .replace("G1 E-.8 F1800", "G10"),
                        {**SPEC, "kind": "retract", "values": [1]})
    assert tune.clean({"kind": "nope"}) is None and tune.clean(None) is None


def test_bambu_3mf_gets_new_gcode_and_md5(tmp_path):
    gcode = layers(12).encode()
    p = tmp_path / "t.gcode.3mf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("Metadata/plate_1.gcode", gcode)
        z.writestr("Metadata/plate_1.gcode.md5", hashlib.md5(gcode).hexdigest().upper())
        z.writestr("3D/3dmodel.model", "<model/>")
    tune.apply(p, {**SPEC, "kind": "temp", "values": [240, 230]})
    with zipfile.ZipFile(p) as z:
        new = z.read("Metadata/plate_1.gcode")
        assert b"M104 S240" in new and b"M104 S230" in new
        assert z.read("Metadata/plate_1.gcode.md5").decode() == hashlib.md5(new).hexdigest().upper()
        assert z.read("3D/3dmodel.model") == b"<model/>"


# ---------------------------------------------------------------- API
@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    monkeypatch.setattr(E.Engine, "_system", lambda self: None)       # never the computer's own OpenSCAD
    monkeypatch.setenv("FAKE_ORCA_LOG", str(tmp_path / "orca.log"))
    monkeypatch.setattr(SE.Engine, "_system", lambda self: None)
    app = create_app(tmp_path / "data")
    with TestClient(app) as c:
        yield app, c, tmp_path


def wait(c, jid, url="/api/generators/jobs/{}", key="state", running=("running",), timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(url.format(jid)).json()
        if j[key] not in running:
            return j
        time.sleep(0.05)
    raise AssertionError("still running")


def test_list_says_openscad_is_missing_and_speaks_danish(env):
    _, c, _ = env
    r = c.get("/api/generators", headers={"X-Lang": "da"}).json()
    assert r["openscad"]["installed"] is False
    titles = {g["id"]: g["title"] for g in r["generators"]}
    assert titles["temp-tower"] == "Temperaturtårn" and titles["label"] == "Skilt"
    lab = next(g for g in r["generators"] if g["id"] == "label")
    assert lab["fields"][0]["options"][0] == ["plate", "Navneskilt (dør, maskine, kasse)"]
    assert c.post("/api/generators/make", json={"generator": "label", "params": {}}).status_code == 400
    assert c.post("/api/generators/make", json={"generator": "nope"}).status_code == 404


def test_make_a_label_and_save_it(env):
    _, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})          # one OpenSCAD for every generator
    assert c.get("/api/generators").json()["openscad"]["installed"]
    job = c.post("/api/generators/make", json={"generator": "label", "params": {"line1": "Værksted"}}).json()
    job = wait(c, job["id"])
    assert job["state"] == "done", job
    log = (tmp / "bin" / "fake_openscad.py.log").read_text()
    assert 'line1="Værksted"' in log and "label.scad" in log
    assert c.get(f"/api/generators/jobs/{job['id']}/model.stl").status_code == 200
    r = c.post(f"/api/generators/jobs/{job['id']}/save", json={"queue": True})
    assert r.status_code == 201, r.text
    f = c.get(f"/api/library/files/{r.json()['file']['id']}").json()
    assert f["folder"] == "Labels" and "Label" in f["tags"]
    # the same label again is made at once
    again = c.post("/api/generators/make", json={"generator": "label", "params": {"line1": "Værksted"}}).json()
    assert again["state"] == "done"


def test_tower_is_tuned_when_sliced(env):
    app, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})
    job = wait(c, c.post("/api/generators/make", json={"generator": "temp-tower",
                                                       "params": {"start": 230, "end": 210, "step": 10}}).json()["id"])
    fid = c.post(f"/api/generators/jobs/{job['id']}/save", json={}).json()["file"]["id"]
    assert app.state.library.meta(fid)["tower"]["values"] == [230, 220, 210]
    # the fake model is tiny: put a real 20 mm cube in its place, so the fake slicer makes 100 layers
    lib = app.state.library
    lib.path(lib.get(fid)).write_bytes(cube_stl(20))
    assert c.put("/api/slicer/path", json={"path": str(FAKE_ORCA)}).status_code == 200
    pid = add_sim(c, "Prusa", model="MK4")
    o = c.get("/api/slicer/options", params={"printer_id": pid}).json()
    r = c.post("/api/slicer/jobs", json={"file_id": fid, "printer_id": pid, "machine": o["machine"],
                                         "process": o["process"], "filament": o["filament"]})
    assert r.status_code == 201, r.text
    j = wait(c, r.json()["id"], "/api/slicer/jobs/{}", "status", ("waiting", "slicing"))
    assert j["status"] == "done", j.get("error")
    text = lib.path(lib.get(j["result_id"])).read_text()
    assert "M104 S230 ; Spoolmill tower: section 1" in text and "M104 S210 ; Spoolmill tower: section 3" in text


# ---------------------------------------------------------------- the real OpenSCAD (CI)
@pytest.mark.skipif(not os.environ.get("SPOOLMILL_OPENSCAD"), reason="set SPOOLMILL_OPENSCAD to a real OpenSCAD")
def test_live_generators(tmp_path):
    eng = E.Engine(tmp_path / "data", lambda k, d=None: os.environ["SPOOLMILL_OPENSCAD"] if k == "gridfinity.openscad" else d)
    for g in C.REGISTRY.values():
        p = g.clean({"line1": "Bambu Lab PLA", "line2": "Jade White"} if g.id == "spool-label" else {})
        out = tmp_path / f"{g.id}.stl"
        t = time.time()
        asyncio.run(eng.render(g.path, g.build(p)["defines"], out))
        print(g.id, round(time.time() - t, 1), "s", out.stat().st_size, "bytes")
        assert out.stat().st_size > 5_000
    g = C.get("label")
    d = g.build(g.clean({"line1": "Hylde 1", "colors": "two", "rim": True}))["defines"]
    for part in ("base", "text"):
        out = tmp_path / f"label-{part}.stl"
        asyncio.run(eng.render(g.path, {**d, "part": C.q(part)}, out))
        assert out.stat().st_size > 2_000


# ---------------------------------------------------------------- two colours
def test_pause_for_a_filament_change_per_printer():
    spec = {"kind": "pause", "base": 1.0, "section": 1, "values": [0]}
    out = tune.apply_text(layers(8), spec).splitlines()
    pauses = [l for l in out if "Spoolmill tower" in l]
    assert len(pauses) == 1 and pauses[0].startswith("M600 ")
    assert out[out.index(pauses[0]) - 1] == ";Z:1.2"            # the first layer above the plate
    klipper = tune.apply_text("; gcode_flavor = klipper\n" + layers(8), spec)
    assert "\nPAUSE ; Spoolmill" in klipper
    bambu = tune.apply_text("; printer_model = Bambu Lab P1S\n" + layers(8), spec)
    assert "\nM400 U1 ; Spoolmill" in bambu


def test_label_colours():
    g = C.get("label")
    assert g.tune(g.clean({})) is None
    assert g.tune(g.clean({"colors": "change"})) == {"kind": "pause", "base": 2.0, "section": 1, "values": [0]}
    with pytest.raises(C.ParamError):
        g.build(g.clean({"colors": "change", "style": "cut"}))
    two = g.build(g.clean({"colors": "two", "style": "cut"}))
    assert two["two"] and two["name"].endswith(".3mf")


def test_two_colour_label_is_one_3mf_with_two_parts(env, tmp_path):
    app, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})
    job = wait(c, c.post("/api/generators/make", json={"generator": "label",
                                                       "params": {"line1": "Hylde 1", "colors": "two"}}).json()["id"])
    assert job["state"] == "done" and job["ext"] == ".3mf", job
    log = (tmp / "bin" / "fake_openscad.py.log").read_text()
    assert 'part="base"' in log and 'part="text"' in log
    r = c.get(f"/api/generators/jobs/{job['id']}/model.3mf")
    assert r.status_code == 200
    p = tmp_path / "x.3mf"
    p.write_bytes(r.content)
    with zipfile.ZipFile(p) as z:
        model = z.read("3D/3dmodel.model").decode()
        cfg = z.read("Metadata/model_settings.config").decode()
    assert model.count("<component objectid=") == 2
    assert 'key="extruder" value="2"' in cfg
    saved = c.post(f"/api/generators/jobs/{job['id']}/save", json={}).json()
    assert saved["file"]["name"].startswith("Label Hylde 1")
    assert app.state.library.get(saved["file"]["id"])["ext"] == ".3mf"


def test_3mf_from_stl(tmp_path):
    from app.generators import threemf
    stl = tmp_path / "c.stl"
    stl.write_bytes(cube_stl(10))
    threemf.write(tmp_path / "o.3mf", 'A "label"', [("Plate", stl), ("Letters", stl)])
    with zipfile.ZipFile(tmp_path / "o.3mf") as z:
        m = z.read("3D/3dmodel.model").decode()
    assert m.count("<vertex ") == 16 and m.count("<triangle ") == 24 and "name='A \"label\"'" in m


def test_live_preview_replaces_a_model_still_being_made(env):
    """The page makes the model again at every change: a newer choice stops the run for the older one."""
    _, c, tmp = env
    exe = fake_openscad(tmp / "bin")
    c.put("/api/gridfinity/path", json={"path": str(exe)})
    slow = c.post("/api/generators/make", json={"generator": "label", "params": {"line1": "SLOW"}}).json()
    assert slow["state"] == "running"
    # without replace, the old rule stands: one at a time
    r = c.post("/api/generators/make", json={"generator": "label", "params": {"line1": "Fast"}})
    assert r.status_code == 400
    new = c.post("/api/generators/make", json={"generator": "label", "params": {"line1": "Fast"}, "replace": True})
    assert new.status_code == 202, new.text
    assert c.get(f"/api/generators/jobs/{slow['id']}").json()["state"] == "cancelled"
    assert wait(c, new.json()["id"])["state"] == "done"
    time.sleep(0.3)
    assert c.get(f"/api/generators/jobs/{slow['id']}").json()["state"] == "cancelled"
    assert c.get(f"/api/generators/jobs/{slow['id']}/model.stl").status_code == 404
    assert not list((tmp / "data" / "generators").glob("*.part.stl"))
