"""Slicing in the app: presets catalog, install logic and slice jobs, driven with a fake OrcaSlicer (tests/fake_orca)."""
import gzip
import json
import struct
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.slicer import engine as E
from app.slicer import profiles as P
from app.slicer.models import cube_stl, model_info
from tests.test_queue_api import add_sim, until

FAKE = Path(__file__).parent / "fake_orca" / "orca-slicer"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_ORCA_LOG", str(tmp_path / "orca.log"))
    monkeypatch.delenv("FAKE_ORCA_FAIL", raising=False)
    monkeypatch.setattr(E.Engine, "_system", lambda self: None)       # never the computer's own OrcaSlicer
    with TestClient(create_app(tmp_path)) as c:
        c.tmp = tmp_path
        yield c


def use_fake(client):
    r = client.put("/api/slicer/path", json={"path": str(FAKE)})
    assert r.status_code == 200, r.text
    assert r.json()["installed"] and r.json()["kind"] == "custom"


def upload(client, name, data, folder=""):
    r = client.post("/api/library/files", files=[("files", (name, data))], data={"folder": folder})
    assert r.status_code == 201, r.text
    return r.json()[0]


def wait_job(client, jid):
    return until(lambda: (j := client.get(f"/api/slicer/jobs/{jid}").json())["status"] in ("done", "failed") and j)


# ---------------------------------------------------------------- catalog
def test_bundled_catalog_matches_printers():
    cat = P.load_catalog()
    assert cat["version"] == E.ORCA_VERSION and len(cat["machines"]) > 500
    names = lambda model, brand="": [cat["machines"][i]["n"] for i in P.match_machines(cat, model, brand)]  # noqa: E731
    assert names("P1S", "bambu")[0] == "Bambu Lab P1S 0.4 nozzle"
    assert names("X1C")[0] == "Bambu Lab X1 Carbon 0.4 nozzle"
    assert names("A1 mini")[0] == "Bambu Lab A1 mini 0.4 nozzle"
    assert names("Original Prusa MK4", "prusa")[0] == "Prusa MK4 0.4 nozzle"
    assert names("K1C", "creality")[0] == "Creality K1C 0.4 nozzle"
    assert names("Centauri Carbon", "elegoo")[0] == "Elegoo Centauri Carbon 0.4 nozzle"
    assert P.match_machines(cat, "") == []
    mi = P.match_machines(cat, "P1S")[0]
    assert any(p["n"] == "0.20mm Standard @BBL X1C" for p in P.processes_for(cat, mi))
    assert "PETG" in P.pick_filament(cat, mi, "PETG")
    # Prusa qualities are linked by a condition, not a list
    mk4s = P.match_machines(cat, "MK4S")[0]
    assert P.processes_for(cat, mk4s)
    assert P.short_name("0.20mm Standard @BBL X1C") == "0.20mm Standard"


def test_build_catalog_from_json_tree(tmp_path):
    root = tmp_path / "profiles"
    (root / "Acme" / "machine").mkdir(parents=True)
    (root / "Acme" / "process").mkdir()
    (root / "Acme" / "filament").mkdir()
    (root / "OrcaFilamentLibrary" / "filament").mkdir(parents=True)
    w = lambda p, d: (root / p).write_text(json.dumps(d))  # noqa: E731
    w("Acme.json", {"machine_list": [{"name": "acme common", "sub_path": "machine/common.json"},
                                     {"name": "Acme One 0.4 nozzle", "sub_path": "machine/one.json"}],
                    "process_list": [{"name": "0.20mm Acme", "sub_path": "process/q.json"},
                                     {"name": "0.12mm Notes", "sub_path": "process/n.json"}],
                    "filament_list": [{"name": "Acme PLA", "sub_path": "filament/pla.json"}]})
    w("Acme/machine/common.json", {"name": "acme common", "instantiation": "false", "nozzle_diameter": ["0.4"],
                                   "printer_notes": "MODEL_ONE"})
    w("Acme/machine/one.json", {"name": "Acme One 0.4 nozzle", "inherits": "acme common", "printer_model": "Acme One",
                                "default_print_profile": "0.20mm Acme"})
    w("Acme/process/q.json", {"name": "0.20mm Acme", "layer_height": "0.2", "compatible_printers": ["Acme One 0.4 nozzle"]})
    w("Acme/process/n.json", {"name": "0.12mm Notes", "layer_height": "0.12",
                              "compatible_printers_condition": "printer_notes=~/.*MODEL_ONE.*/ and nozzle_diameter[0]==0.4"})
    w("Acme/filament/pla.json", {"name": "Acme PLA", "filament_type": ["PLA"], "compatible_printers": ["Acme One 0.4 nozzle"]})
    w("OrcaFilamentLibrary.json", {"filament_list": [{"name": "Generic PETG @System", "sub_path": "filament/petg.json"}]})
    w("OrcaFilamentLibrary/filament/petg.json", {"name": "Generic PETG @System", "filament_type": ["PETG"]})
    cat = P.build_catalog(root, "x")
    assert [m["n"] for m in cat["machines"]] == ["Acme One 0.4 nozzle"] and cat["machines"][0]["z"] == 0.4
    assert {p["n"] for p in P.processes_for(cat, 0)} == {"0.20mm Acme", "0.12mm Notes"}
    assert P.pick_filament(cat, 0, "PETG") == "Generic PETG @System"
    assert P.pick_filament(cat, 0, "PLA") == "Acme PLA"
    P.load_catalog.cache_clear()
    assert P.load_catalog(str(root))["machines"][0]["n"] == "Acme One 0.4 nozzle"
    P.load_catalog.cache_clear()


def test_bundled_file_is_small():
    data = P.BUNDLED.read_bytes()
    assert len(data) < 300_000 and json.loads(gzip.decompress(data))["machines"]


# ---------------------------------------------------------------- platform and install
def test_platform_checks(monkeypatch):
    monkeypatch.setattr(E, "system_key", lambda: ("linux", "aarch64"))
    monkeypatch.setattr(E, "glibc_version", lambda: (2, 36))
    ok, why = E.check_platform()
    assert not ok and "Trixie" in why
    monkeypatch.setattr(E, "glibc_version", lambda: (2, 41))
    assert E.check_platform() == (True, "")
    monkeypatch.setattr(E, "system_key", lambda: ("linux", "armv7l"))
    assert "64-bit" in E.check_platform()[1]
    monkeypatch.setattr(E, "system_key", lambda: ("windows", "x86_64"))
    assert E.check_platform()[0]
    for key, (name, sha, mb) in E.ASSETS.items():
        assert E.ORCA_VERSION in name and len(sha) == 64 and mb > 50


def test_appimage_offset(tmp_path):
    # a minimal 64-bit ELF header: section headers at 1000, 10 entries of 64 bytes
    head = bytearray(64)
    head[:4] = b"\x7fELF"
    head[4] = 2
    struct.pack_into("<Q", head, 0x28, 1000)
    struct.pack_into("<HH", head, 0x3A, 64, 10)
    f = tmp_path / "x.AppImage"
    f.write_bytes(bytes(head) + b"\0" * 100)
    assert E.appimage_offset(f) == 1640
    f.write_bytes(b"nope" * 20)
    with pytest.raises(E.SlicerError):
        E.appimage_offset(f)


def test_install_checks_the_download(tmp_path, monkeypatch):
    import asyncio

    import httpx
    payload = b"PK-not-really"
    monkeypatch.setattr(E, "system_key", lambda: ("windows", "x86_64"))
    monkeypatch.setattr(E, "check_platform", lambda: (True, ""))
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=payload))
    eng = E.Engine(tmp_path)

    async def go():
        async with httpx.AsyncClient(transport=transport) as c:
            await eng.install(c)
    with pytest.raises(E.SlicerError) as e:
        asyncio.run(go())
    assert "damaged" in str(e.value)
    assert not eng.install_state["running"] and eng.install_state["error"]
    assert not (tmp_path / "slicer" / "orca").exists()
    # with the right hash a Windows zip is unpacked and found
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("OrcaSlicer/orca-slicer.exe", b"MZ")
        z.writestr("OrcaSlicer/resources/profiles/BBL.opc", b"x")
    payload = buf.getvalue()
    import hashlib
    name = E.ASSETS[("windows", "x86_64")][0]
    monkeypatch.setitem(E.ASSETS, ("windows", "x86_64"), (name, hashlib.sha256(payload).hexdigest(), 1))
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=payload))
    monkeypatch.setattr(E.Engine, "_system", lambda self: None)
    asyncio.run(go())
    inst = eng.find(fresh=True)
    assert inst.kind == "own" and inst.cmd[0].endswith("orca-slicer.exe") and inst.version == E.ORCA_VERSION
    assert inst.profiles.endswith("profiles")
    eng.remove()
    assert eng.find(fresh=True) is None


def test_explain_exit():
    assert "too big" in E.explain_exit(256 - 50, "", {})
    assert "Nothing to slice" in E.explain_exit(206, "", {"error_string": "The plate has nothing to slice"})
    assert "libwebkit2gtk" in E.explain_exit(127, "orca-slicer: error while loading shared libraries: "
                                                  "libwebkit2gtk-4.1.so.0: cannot open shared object file", {})
    assert "Trixie" in E.explain_exit(1, "version `GLIBC_2.38' not found", {})


# ---------------------------------------------------------------- 3D models in the library
def test_stl_in_library_gets_size_and_picture(client):
    f = upload(client, "Terning.stl", cube_stl(20))
    assert f["sliced"] is False and f["ext"] == ".stl" and f["name"] == "Terning"
    assert f["model"]["size_mm"] == [20.0, 20.0, 20.0] and f["model"]["triangles"] == 12
    assert f["has_thumb"] and client.get(f["thumbnail_url"]).content.startswith(b"\x89PNG")
    assert upload(client, "Del.STP", b"ISO-10303-21;")["ext"] == ".step"


def test_model_info_reads_ascii_and_obj(tmp_path):
    a = tmp_path / "a.stl"
    a.write_text("solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 5 2\nendloop\nendfacet\nendsolid\n")
    assert model_info(a)["size_mm"] == [10.0, 5.0, 2.0]
    o = tmp_path / "b.obj"
    o.write_text("v 0 0 0\nv 4 0 0\nv 4 4 0\nv 0 4 3\nf 1 2 3 4\n")
    assert model_info(o)["triangles"] == 2
    bad = tmp_path / "c.stl"
    bad.write_bytes(b"\x00" * 10)
    assert model_info(bad) == {}


# ---------------------------------------------------------------- slicing
def test_status_without_slicer(client):
    s = client.get("/api/slicer/status").json()
    assert s["installed"] is False and s["pinned"] == E.ORCA_VERSION and "jobs" in s
    f = upload(client, "Krog.stl", cube_stl())
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "machine": "a", "process": "b", "filament": "c"})
    assert r.status_code == 400 and "OrcaSlicer" in r.json()["detail"]
    assert client.put("/api/slicer/path", json={"path": "/nope/orca"}).status_code == 400
    assert "slicer.path" not in client.get("/api/settings").json()


def test_options_follow_the_printer(client):
    use_fake(client)
    pid = add_sim(client, "Bambu", model="P1S")
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["machine"] == "Bambu Lab P1S 0.4 nozzle" and o["matched"]
    assert o["process"] == "0.20mm Standard @BBL X1C"
    assert any(p["label"] == "0.20mm Standard" for p in o["processes"])
    assert o["filament"] and o["output"] == "gcode"          # a simulator isn't a Bambu printer
    o2 = client.get("/api/slicer/options", params={"machine": "Creality K1C 0.4 nozzle"}).json()
    assert o2["machine"] == "Creality K1C 0.4 nozzle" and o2["processes"]
    hits = client.get("/api/slicer/machines", params={"q": "prusa mk4s"}).json()
    assert hits and all("MK4S" in h["name"] for h in hits)


def test_slice_stl_into_gcode(client):
    use_fake(client)
    pid = add_sim(client, "Bambu", model="P1S")
    f = upload(client, "Krog.stl", cube_stl(), folder="Kroge")
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    petg = next(x["name"] for x in o["filaments"] if x["type"] == "PETG")
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "printer_id": pid, "machine": o["machine"],
                                              "process": o["process"], "filament": petg, "supports": "auto",
                                              "infill": 25, "copies": 2})
    assert r.status_code == 201, r.text
    j = wait_job(client, r.json()["id"])
    assert j["status"] == "done", j
    g = client.get(f"/api/library/files/{j['result_id']}").json()
    assert g["ext"] == ".gcode" and g["sliced"] and g["folder"] == "Kroge" and g["name"] == "Krog"
    assert g["est_time_s"] == 3723 and g["filament_type"] == "PETG"
    assert g["sliced_from"]["file_id"] == f["id"] and g["sliced_from"]["process"] == o["process"]
    assert g["sliced_from"]["settings"] == "0.20mm Standard · " + petg.split(" @")[0]
    log = [json.loads(x) for x in (client.tmp / "orca.log").read_text().splitlines()]
    args = log[0]["args"]
    assert "--repetitions" in args and args[args.index("--repetitions") + 1] == "2"
    assert "--arrange" in args and "--export-3mf" not in args
    datadir = Path(args[args.index("--datadir") + 1])
    assert datadir == client.tmp / "slicer" / "orca-data" and all(
        Path(f).parent.parent.parent.parent == datadir for f in args[args.index("--load-settings") + 1].split(";"))
    proc = next(x["process"] for x in log if "process" in x)
    assert proc["enable_support"] == "1" and proc["sparse_infill_density"] == "25%"
    # the presets written for the run are gone again, and the choice is remembered for the printer
    user = client.tmp / "slicer" / "orca-data" / "user" / "default"
    assert not list(user.rglob("*.json"))
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["filament"] == petg and o["supports"] == "auto" and o["infill"] == 25
    # the sliced file can go straight in the queue
    assert client.post("/api/queue/items", json={"file_id": g["id"]}).status_code == 201


def test_bambu_gets_a_sliced_3mf(client, monkeypatch):
    use_fake(client)
    import app.slicer.service as S
    monkeypatch.setattr(S, "wants_3mf", lambda pv, machine: True)
    f = upload(client, "Skilt.stl", cube_stl(30))
    j = client.post("/api/slicer/jobs", json={"file_id": f["id"], "machine": "Bambu Lab P1S 0.4 nozzle",
                                              "process": "0.20mm Standard @BBL X1C",
                                              "filament": "Bambu PLA Basic @BBL X1C"}).json()
    j = wait_job(client, j["id"])
    g = client.get(f"/api/library/files/{j['result_id']}").json()
    assert j["status"] == "done" and g["filename"] == "Skilt.gcode.3mf" and g["sliced"]


def test_failed_slice_says_why(client, monkeypatch):
    use_fake(client)
    monkeypatch.setenv("FAKE_ORCA_FAIL", "-50")
    f = upload(client, "Stor.stl", cube_stl(500))
    j = client.post("/api/slicer/jobs", json={"file_id": f["id"], "machine": "Bambu Lab P1S 0.4 nozzle",
                                              "process": "0.20mm Standard @BBL X1C",
                                              "filament": "Generic PLA @System"}).json()
    j = wait_job(client, j["id"])
    assert j["status"] == "failed" and "too big" in j["error"]
    assert client.get("/api/library/search").json()["total"] == 1


def test_sliced_files_cant_be_sliced_again(client):
    use_fake(client)
    f = upload(client, "a.gcode", b"; generated by OrcaSlicer\nG28\n")
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "machine": "a", "process": "b", "filament": "c"})
    assert r.status_code == 400
    f = upload(client, "b.stl", cube_stl(5))
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"]})
    assert r.status_code == 400 and "Choose" in r.json()["detail"]


def test_self_test_with_fake(client):
    use_fake(client)
    r = client.post("/api/slicer/test").json()
    assert r["ok"] and r["gcode_lines"] > 3, r


# ---------------------------------------------------------------- plate view and layer view
def test_catalog_knows_the_plate_size():
    cat = P.load_catalog()
    p1s = next(m for m in cat["machines"] if m["n"] == "Bambu Lab P1S 0.4 nozzle")
    assert p1s["b"] == [0, 0, 256, 256, 250]


def test_place_mesh_turns_scales_and_moves(tmp_path):
    from app.slicer.models import check_place, place_mesh
    src = tmp_path / "c.stl"
    src.write_bytes(cube_stl(20))
    assert check_place({"m": [1, 0, 0, 0, 1, 0, 0, 0, -1], "c": [0, 0]}) is None      # a mirror
    assert check_place({"m": [1, 0], "c": [0, 0]}) is None
    assert check_place({"m": ["x"] * 9, "c": [0, 0]}) is None
    # turn 90 degrees around X and double the size, middle at (100, 50)
    pl = check_place({"m": [2, 0, 0, 0, 0, -2, 0, 2, 0], "c": [100, 50]})
    lo, hi = place_mesh(src, "c.stl", tmp_path / "out.stl", pl)
    assert [round(v, 3) for v in lo] == [80, 30, 0] and [round(v, 3) for v in hi] == [120, 70, 40]


def test_slice_with_the_plate_view_placement(client):
    use_fake(client)
    pid = add_sim(client, "Bambu", model="P1S")
    f = upload(client, "Krog.stl", cube_stl())
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["bed"] == [0, 0, 256, 256, 250]
    base = {"file_id": f["id"], "printer_id": pid, "machine": o["machine"], "process": o["process"],
            "filament": o["filament"]}
    r = client.post("/api/slicer/jobs", json={**base, "place": {"m": [1.5, 0, 0, 0, 1.5, 0, 0, 0, 1.5], "c": [60, 200]}})
    j = wait_job(client, r.json()["id"])
    assert j["status"] == "done", j
    log = [json.loads(x) for x in (client.tmp / "orca.log").read_text().splitlines()]
    args = log[0]["args"]
    assert args[args.index("--arrange") + 1] == "0" and args[0].endswith("model.stl")
    lo, hi = next(x["model"] for x in log if "model" in x)
    assert [round(v, 2) for v in lo] == [45, 185, 0] and [round(v, 2) for v in hi] == [75, 215, 30]
    # too big for the plate: a clear message, OrcaSlicer isn't asked
    r = client.post("/api/slicer/jobs", json={**base, "place": {"m": [20, 0, 0, 0, 20, 0, 0, 0, 20], "c": [128, 128]}})
    j = wait_job(client, r.json()["id"])
    assert j["status"] == "failed" and "fit" in j["error"]
    # without a placement OrcaSlicer arranges it as before
    (client.tmp / "orca.log").unlink()
    j = wait_job(client, client.post("/api/slicer/jobs", json=base).json()["id"])
    args = json.loads((client.tmp / "orca.log").read_text().splitlines()[0])["args"]
    assert args[args.index("--arrange") + 1] == "1"


GCODE = """; printable_area = 0x0,200x0,200x180,0x180
; max_print_height = 190
G90
M82
G92 E0
G1 Z0.3 F600
G1 X10 Y10
;TYPE:External perimeter
G1 X20 Y10 E1
G1 X20 Y20 E2
G1 Z0.5
G1 X30 Y30
G1 Z0.3
;TYPE:Internal infill
G1 X40 Y30 E3
G1 Z0.5
G1 E2.5 ; retract
G1 X10 Y10
G1 E3
;TYPE:Support material
G1 X20 Y10 E4
G2 X30 Y20 I0 J10 E5
G1 Z0.7
G1 X10 Y10
"""


def test_gcode_preview_parse(tmp_path):
    from app.slicer import preview as PV
    import io
    layers, info = PV.parse(io.StringIO(GCODE))
    assert [round(z, 2) for z, _, _ in layers] == [0.3, 0.5]
    z, xy, kinds = layers[0]
    # first layer: two walls, then a jump (move) and infill at the same height after a z-hop
    assert list(kinds) == [0, 1, 1, 0, 3]
    assert xy[:6] == [10, 10, 20, 10, 20, 20]
    z, xy, kinds = layers[1]
    assert kinds[0] == 0 and set(kinds[1:]) == {5} and len(kinds) > 4          # the arc became several lines
    assert abs(xy[-2] - 30) < 1e-6 and abs(xy[-1] - 20) < 1e-6
    assert info["bed"] == [0, 0, 200, 180, 190]
    assert PV.kind_of("Top surface") == 4 and PV.kind_of("Outer wall") == 1 and PV.kind_of("Sparse infill") == 3
    assert PV.kind_of("WALL-INNER") == 2 and PV.kind_of("Bridge infill") == 7 and PV.kind_of("Custom") == 8


def test_layer_view_api(client):
    f = upload(client, "Krog.gcode", GCODE.encode())
    idx = client.get(f"/api/slicer/preview/{f['id']}").json()
    assert [ly[0] for ly in idx["layers"]] == [0.3, 0.5] and idx["bed"] == [0, 0, 200, 180, 190]
    raw = client.get(f"/api/slicer/preview/{f['id']}/layers", params={"start": 0, "end": 1}).content
    n = idx["layers"][0][2]
    assert len(raw) == n * 9 + (-n) % 4
    assert struct.unpack_from("<2f", raw, 0) == (10, 10) and raw[n * 8:n * 9] == bytes([0, 1, 1, 0, 3])
    both = client.get(f"/api/slicer/preview/{f['id']}/layers", params={"start": 0, "end": 5}).content
    assert len(both) == sum(ly[2] * 9 + (-ly[2]) % 4 for ly in idx["layers"])
    # a sliced Bambu .3mf: the G-code inside it
    buf = __import__("io").BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Metadata/plate_1.gcode", GCODE)
        z.writestr("3D/3dmodel.model", "<model/>")
    g = upload(client, "Krog.gcode.3mf", buf.getvalue())
    assert len(client.get(f"/api/slicer/preview/{g['id']}").json()["layers"]) == 2
    # a model has no layers
    m = upload(client, "Krog.stl", cube_stl())
    assert client.get(f"/api/slicer/preview/{m['id']}").status_code == 409
    assert client.get("/api/slicer/preview/9999").status_code == 404
    # deleted files lose their preview when the app starts again
    client.delete(f"/api/library/files/{f['id']}")
    from app.slicer.preview import Previews
    pv = Previews(client.tmp / "slicer" / "preview")
    pv.prune({g["id"]})
    assert not list((client.tmp / "slicer" / "preview").glob(f"{f['id']}-*"))
    assert list((client.tmp / "slicer" / "preview").glob(f"{g['id']}-*"))


# ---------------------------------------------------------------- own settings, quality levels, the spool
from app.slicer import tuning as T  # noqa: E402


def presets_of(client):
    out = {}
    for x in (json.loads(x) for x in (client.tmp / "orca.log").read_text().splitlines()):
        for k in ("process", "filament", "machine"):
            if k in x:
                out[k] = x[k]
    return out


def test_quality_levels_fast_normal_fine():
    cat = P.load_catalog()
    for name in ("Bambu Lab P1S 0.4 nozzle", "Prusa MK4 0.4 nozzle"):
        mi = next(i for i, m in enumerate(cat["machines"]) if m["n"] == name)
        lv = P.quality_levels(P.processes_for(cat, mi), cat["machines"][mi]["dp"])
        assert lv["normal"] == cat["machines"][mi]["dp"]
        lh = {k: P.layer_height({"n": v}) for k, v in lv.items()}
        assert lh["fine"] < lh["normal"] < lh["fast"], lv
    assert P.quality_levels([{"n": "0.20mm Standard @X", "lh": None}], "0.20mm Standard @X") == {"normal": "0.20mm Standard @X"}
    assert P.quality_levels([], "") == {}


def test_spool_finds_the_makers_preset():
    cat = P.load_catalog()
    mi = next(i for i, m in enumerate(cat["machines"]) if m["n"] == "Bambu Lab P1S 0.4 nozzle")
    m = lambda *a: P.match_filament(cat, mi, *a)  # noqa: E731
    assert m("Polymaker", "PolyTerra PLA Charcoal Black", "PLA") == ("PolyTerra PLA @BBL X1C", True)
    assert m("eSUN", "PLA+", "PLA") == ("eSUN PLA+ @BBL X1C", True)
    assert m("Bambu Lab", "PLA Matte", "PLA")[0].startswith("Bambu PLA Matte @")
    assert m("Sunlu", "PLA Matte", "PLA")[0].startswith("SUNLU PLA Matte")
    # only maker + material: the maker's plain preset, never a special one (HT-PLA); none -> generic
    assert m("Polymaker", "", "PLA") == ("Generic PLA", False)
    assert m("Nobody", "", "PETG") == ("Generic PETG", False)


def test_tuning_checks_and_overrides():
    assert T.clean_extra({"layer_height": "0,16", "spiral_mode": "true", "wall_generator": "arachne", "x": ""}) == \
        {"layer_height": "0.16", "spiral_mode": "1", "wall_generator": "arachne"}
    for bad in ({"layer_height": "thin"}, {"top_shell_layers": "2.5"}, {"nozzle_temperature": "900"},
                {"seam_position": "left"}, {"Bad Key": "1"}, {"wall_generator": "a\nb"}):
        with pytest.raises(ValueError):
            T.clean_extra(bad)
    ov = T.overrides("everywhere", 20, 4, "on", {"nozzle_temperature": "215", "retraction_length": "0.8",
                                                 "bed_temperature": "60", "support_type": "normal(auto)"})
    assert ov["process"] == {"support_type": "normal(auto)", "enable_support": "1", "support_on_build_plate_only": "0",
                             "sparse_infill_density": "20%", "wall_loops": "4", "brim_type": "outer_only",
                             "brim_width": "5"}
    assert ov["filament"]["nozzle_temperature"] == ["215"] and ov["filament"]["hot_plate_temp"] == ["60"]
    assert ov["filament"]["textured_plate_temp_initial_layer"] == ["60"] and ov["machine"] == {"retraction_length": ["0.8"]}
    assert T.overrides(brim="off")["process"]["brim_type"] == "no_brim"
    assert T.section_of("filament_retraction_length") == "filament" and T.section_of("wipe_distance") == "machine"


def test_every_setting_label_has_danish():
    from tests.test_i18n import danish
    da = danish()
    texts = {s["group"] for s in T.SETTINGS} | {s["label"] for s in T.SETTINGS} | \
        {lab for s in T.SETTINGS for v, lab in s.get("choices", []) if v != lab}
    assert not sorted(texts - set(da) - {"Normal"})


def test_slice_with_own_settings(client):
    use_fake(client)
    pid = add_sim(client, "Bambu", model="P1S")
    f = upload(client, "Krog.stl", cube_stl())
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert set(o["levels"]) == {"fast", "normal", "fine"} and o["levels"]["normal"] == o["process"]
    assert o["brim"] == "auto" and o["extra"] == {} and o["walls"] is None
    bad = client.post("/api/slicer/jobs", json={"file_id": f["id"], "printer_id": pid, "machine": o["machine"],
                                                "process": o["process"], "filament": o["filament"],
                                                "extra": {"nozzle_temperature": 999}})
    assert bad.status_code == 400 and "Nozzle temperature" in bad.json()["detail"]
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "printer_id": pid, "machine": o["machine"],
                                              "process": o["levels"]["fine"], "filament": o["filament"], "walls": 3,
                                              "brim": "off", "extra": {"nozzle_temperature": 225, "z_hop": "0.4",
                                                                       "ironing_type": "top", "spiral_mode": False}})
    assert r.status_code == 201, r.text
    j = wait_job(client, r.json()["id"])
    assert j["status"] == "done", j
    pr = presets_of(client)
    assert pr["process"]["inherits"] == o["levels"]["fine"] and pr["process"]["wall_loops"] == "3"
    assert pr["process"]["brim_type"] == "no_brim" and pr["process"]["ironing_type"] == "top"
    assert pr["process"]["spiral_mode"] == "0"
    assert pr["filament"]["nozzle_temperature"] == ["225"] and pr["machine"]["z_hop"] == ["0.4"]
    g = client.get(f"/api/library/files/{j['result_id']}").json()
    assert g["sliced_from"]["walls"] == 3 and g["sliced_from"]["changes"] == "3 walls, 4 more"
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()       # remembered for the printer
    assert o["walls"] == 3 and o["brim"] == "off" and o["extra"]["nozzle_temperature"] == "225"


def test_saved_settings(client):
    body = {"name": "Stærke dele", "supports": "auto", "infill": 40, "walls": 4, "brim": "on",
            "extra": {"top_shell_layers": 6}}
    p = client.post("/api/slicer/profiles", json=body)
    assert p.status_code == 201, p.text
    p = p.json()
    assert p["extra"] == {"top_shell_layers": "6"} and p["walls"] == 4
    assert client.post("/api/slicer/profiles", json={**body, "name": "stærke DELE"}).status_code == 400
    assert client.post("/api/slicer/profiles", json={**body, "name": " "}).status_code == 400
    assert client.post("/api/slicer/profiles", json={**body, "name": "X", "extra": {"layer_height": "x"}}).status_code == 400
    client.post("/api/slicer/profiles", json={"name": "Alpha"})
    tu = client.get("/api/slicer/tuning").json()
    assert [x["name"] for x in tu["profiles"]] == ["Alpha", "Stærke dele"]
    assert "Speed" in tu["groups"] and any(s["key"] == "layer_height" for s in tu["settings"])
    r = client.put(f"/api/slicer/profiles/{p['id']}", json={**body, "infill": 50})
    assert r.status_code == 200 and r.json()["infill"] == 50
    assert client.put("/api/slicer/profiles/nope", json=body).status_code == 404
    assert client.delete(f"/api/slicer/profiles/{p['id']}").status_code == 204
    assert client.delete(f"/api/slicer/profiles/{p['id']}").status_code == 404
    assert [x["name"] for x in client.get("/api/slicer/tuning").json()["profiles"]] == ["Alpha"]


def test_spool_in_the_printer_picks_the_filament(client):
    use_fake(client)
    pid = add_sim(client, "Bambu", model="P1S")
    t = client.post("/api/filament/types", json={"vendor": "Polymaker", "name": "PolyTerra PLA", "material": "PLA",
                                                  "extruder_temp": 210, "bed_temp": 55}).json()
    s = client.post("/api/filament/spools", json={"filament_id": t["id"]}).json()[0]
    assert client.post(f"/api/filament/spools/{s['id']}/load", json={"printer_id": pid, "slot": 0}).status_code == 200
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["filament"] == "PolyTerra PLA @BBL X1C" and o["spool"]["maker_preset"]
    assert o["spool"]["label"] == "Polymaker PolyTerra PLA"
    # a maker without OrcaSlicer presets: generic, with the spool's own temperatures
    t2 = client.post("/api/filament/types", json={"vendor": "Nordisk Filament", "name": "PETG", "material": "PETG",
                                                   "extruder_temp": 238, "bed_temp": 75}).json()
    s2 = client.post("/api/filament/spools", json={"filament_id": t2["id"]}).json()[0]
    client.post(f"/api/filament/spools/{s2['id']}/load", json={"printer_id": pid, "slot": 0})
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["filament"] == "Generic PETG" and not o["spool"]["maker_preset"] and o["spool"]["extruder_temp"] == 238
    f = upload(client, "Krog.stl", cube_stl())
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "printer_id": pid, "machine": o["machine"],
                                              "process": o["process"], "filament": o["filament"],
                                              "spool_id": o["spool"]["id"]})
    assert wait_job(client, r.json()["id"])["status"] == "done"
    fil = presets_of(client)["filament"]
    assert fil["nozzle_temperature"] == ["238"] and fil["hot_plate_temp"] == ["75"]
    # the owner picks another preset for this filament: it is remembered for the next spool of it
    other = next(x["name"] for x in o["filaments"] if x["type"] == "PETG" and x["name"] != "Generic PETG")
    r = client.post("/api/slicer/jobs", json={"file_id": f["id"], "printer_id": pid, "machine": o["machine"],
                                              "process": o["process"], "filament": other, "spool_id": o["spool"]["id"],
                                              "extra": {"nozzle_temperature": 245}})
    assert wait_job(client, r.json()["id"])["status"] == "done"
    assert presets_of(client)["filament"]["nozzle_temperature"] == ["245"]
    assert client.get("/api/slicer/options", params={"printer_id": pid}).json()["filament"] == other


def test_bambu_spool_read_by_the_ams(client, monkeypatch):
    pid = add_sim(client, "Bambu", model="P1S")
    svc = client.app.state.slicer
    real = svc.manager.printer_view

    def view(p):
        v = dict(real(p))
        v["state"] = {**(v.get("state") or {}), "extra": {"ams": [{"type": "PETG", "name": "PETG HF"}]}}
        return v
    monkeypatch.setattr(svc.manager, "printer_view", view)
    o = client.get("/api/slicer/options", params={"printer_id": pid}).json()
    assert o["filament"].startswith("Bambu PETG HF @") and o["filament_reason"] == "printer_spool"
