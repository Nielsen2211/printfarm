"""QR codes on printers (app/static/printer-qr.js, app/static/qr-3d.js).

A scanned code opens #/printer/<id>. That page only uses existing API calls, so what matters here is that login and
roles apply to every one of them: a viewer sees the printer, an operator can clear the plate, pause and change the
spool, and nobody without a login gets anything. The 3D tag is built in the browser; it is checked with Node when
Node is there (GitHub's runners have it).
"""
import json
import shutil
import subprocess
import zipfile
from io import BytesIO
from pathlib import Path
from xml.dom import minidom

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

PW = "korrekt hest batteri"
STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


@pytest.fixture()
def owner(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        assert c.post("/api/auth/password", json={"new": PW, "username": "Rasmus"}).status_code == 200
        c.put("/api/settings", json={"modules.filament": True})
        yield c


def person(owner, name, role):
    r = owner.post("/api/auth/users", json={"username": name, "password": "hemmelig kode 1", "role": role})
    assert r.status_code == 201, r.text
    c = TestClient(owner.app)
    assert c.post("/api/auth/login", json={"username": name, "password": "hemmelig kode 1"}).status_code == 200
    return c


def printer(owner, initial="printing"):
    r = owner.post("/api/printers", json={"name": "P1S", "kind": "simulator",
                                          "config": {"speed": 1, "initial": initial, "duration_s": 3600}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def spool(owner):
    r = owner.post("/api/filament/spools", json={"material": "PLA", "color_name": "White", "location": "Shelf A"})
    assert r.status_code == 201, r.text
    return r.json()[0]["id"]


READS = ("/api/printers", "/api/filament/overview", "/api/filament/spools", "/api/gettingstarted")


def test_scanning_without_a_login_shows_the_login(owner):
    pid = printer(owner)
    anon = TestClient(owner.app)
    assert anon.get("/").status_code == 200  # the app loads and shows the login, then returns to #/printer/<id>
    for path in READS:
        assert anon.get(path).status_code == 401, path
    assert anon.post(f"/api/printers/{pid}/clear-plate").status_code == 401


def test_view_only_can_look_but_not_clear_the_plate(owner):
    pid, sid = printer(owner, "finished"), spool(owner)
    bo = person(owner, "Bo", "viewer")
    for path in READS:
        assert bo.get(path).status_code == 200, path
    for path in (f"/api/printers/{pid}/clear-plate", f"/api/printers/{pid}/pause", f"/api/printers/{pid}/cancel"):
        assert bo.post(path).status_code == 403, path
    assert bo.post(f"/api/filament/spools/{sid}/load", json={"printer_id": pid, "slot": 0}).status_code == 403


def test_operator_can_clear_pause_and_change_the_spool(owner):
    done, busy, sid = printer(owner, "finished"), printer(owner, "printing"), spool(owner)
    ole = person(owner, "Ole", "operator")
    for path in READS:
        assert ole.get(path).status_code == 200, path
    assert ole.post(f"/api/printers/{done}/clear-plate").status_code == 200
    assert ole.post(f"/api/printers/{busy}/pause").status_code == 200
    r = ole.post(f"/api/filament/spools/{sid}/load", json={"printer_id": busy, "slot": 0})
    assert r.status_code == 200 and r.json()["printer_id"] == busy
    ov = ole.get("/api/filament/overview").json()
    assert [s["id"] for p in ov["printers"] if p["id"] == busy for s in p["spools"]] == [sid]


def test_code_page_does_not_take_the_notification_link():
    """Notifications link to #/p/<id> (the printer window on the dashboard); the code uses #/printer/<id>."""
    src = (STATIC / "printer-qr.js").read_text()
    assert "/#/printer/${id}" in src and r"match: /^printer\/(\d+)$/" in src
    assert r"^p\/(\d+)$" in (STATIC / "pages" / "dashboard.js").read_text()


NODE_CHECK = """
import { qrMatrix } from "%(static)s/qr.js";
import { tagModel, to3mf, toStl } from "%(static)s/qr-3d.js";
const textGrid = () => ({ grid: [[true, false, true], [true, true, false], [false, true, true]] });
const tags = [1, 2, 3].map((i) => tagModel(qrMatrix("http://192.168.1.20:8080/#/printer/" + i), { size: 40, name: "P" + i, textGrid }));
const out = { parts: [] };
for (const p of tags[0].parts) {
  const edges = new Map();
  for (const [a, b, c] of p.mesh.tris) for (const [x, y] of [[a, b], [b, c], [c, a]]) edges.set(x + "," + y, (edges.get(x + "," + y) || 0) + 1);
  let bad = 0;
  for (const [k, n] of edges) { const [x, y] = k.split(","); if (n !== 1 || edges.get(y + "," + x) !== 1) bad++; }
  let vol = 0;
  for (const t of p.mesh.tris) {
    const [A, B, C] = t.map((i) => p.mesh.verts[i]);
    vol += (A[0] * (B[1] * C[2] - B[2] * C[1]) - A[1] * (B[0] * C[2] - B[2] * C[0]) + A[2] * (B[0] * C[1] - B[1] * C[0])) / 6;
  }
  out.parts.push({ name: p.name, bad, vol });
}
out.size = [tags[0].width, tags[0].height, tags[0].cell];
out.zip = Buffer.from(to3mf(tags)).toString("base64");
out.stl = toStl(tags).length;
out.tris = tags.reduce((s, t) => s + t.parts.reduce((x, p) => x + p.mesh.tris.length, 0), 0);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="Node is not installed")
def test_3d_tag_is_a_clean_two_colour_3mf(tmp_path):
    script = tmp_path / "check.mjs"
    script.write_text(NODE_CHECK % {"static": STATIC.as_posix()})
    out = json.loads(subprocess.run(["node", str(script)], capture_output=True, text=True, check=True).stdout)
    plate, code = out["parts"]
    assert plate["name"] == "Plate" and code["name"] == "Code"
    # every edge has exactly two faces and they point outwards: a slicer sees a clean, closed mesh
    assert plate["bad"] == 0 and code["bad"] == 0
    assert plate["vol"] > 0 and code["vol"] > 0
    width, height, cell = out["size"]
    assert width == 40 and height > 40 and 0.8 <= cell <= 1.5
    assert out["stl"] == 84 + out["tris"] * 50
    z = zipfile.ZipFile(BytesIO(__import__("base64").b64decode(out["zip"])))
    assert z.testzip() is None
    assert set(z.namelist()) == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"}
    doc = minidom.parseString(z.read("3D/3dmodel.model"))
    objects = doc.getElementsByTagName("object")
    tags = [o for o in objects if o.getElementsByTagName("components")]
    assert [o.getAttribute("name") for o in tags] == ["P1", "P2", "P3"]
    assert all(len(o.getElementsByTagName("component")) == 2 for o in tags)  # plate + code as two parts
    assert len(doc.getElementsByTagName("item")) == 3
    colours = [b.getAttribute("displaycolor") for b in doc.getElementsByTagName("base")]
    assert colours == ["#FFFFFFFF", "#000000FF"]


# ---------------------------------------------------------------- "I put red PLA in" and storage-place codes
from app.scan.routes import EXTERNAL_SLOT, slot_numbers  # noqa: E402


def add_spool(c, **kw):
    body = {"material": "PLA", "color_name": "Red", "color_hex": "#c12e1f", **kw}
    r = c.post("/api/filament/spools", json=body)
    assert r.status_code == 201, r.text
    return [s["id"] for s in r.json()]


def test_fill_takes_the_open_spool_first_then_the_oldest(owner):
    pid = printer(owner, "finished")
    sealed = add_spool(owner, count=2, location="Shelf A")
    opened = add_spool(owner, state="opened", remaining_g=300, location="Dry box")[0]
    add_spool(owner, material="PETG", color_name="Black", color_hex="#111111")
    d = owner.get(f"/api/scan/printers/{pid}/fill").json()
    assert [s["slot"] for s in d["slots"]] == [0]  # a printer without AMS has one place for a spool
    red = next(k for k in d["kinds"] if k["material"] == "PLA")
    assert red["count"] == 3 and red["pick"]["id"] == opened and [s["id"] for s in red["others"]] == sealed
    assert d["kinds"][0]["material"] == "PLA"  # the kind with an open spool comes first
    # without the open one, the oldest sealed spool is taken
    owner.post(f"/api/filament/spools/{opened}/load", json={"printer_id": pid, "slot": 0})
    red = next(k for k in owner.get(f"/api/scan/printers/{pid}/fill").json()["kinds"] if k["material"] == "PLA")
    assert red["pick"]["id"] == sealed[0]


def test_slots_come_from_the_printer():
    plain = {"kind": "moonraker", "model": "Voron 2.4"}
    assert slot_numbers(plain, {}, []) == [0]
    assert slot_numbers({"kind": "prusalink", "model": "MK4S MMU3"}, {}, []) == [0, 1, 2, 3, 4]
    assert slot_numbers({"kind": "creality", "model": "K2 Plus CFS"}, {}, []) == [0, 1, 2, 3]
    # Bambu: the external holder, plus the AMS slots the printer reports (also empty ones), none without an AMS
    assert slot_numbers({"kind": "bambu", "model": "P1S"}, {}, []) == [EXTERNAL_SLOT]
    two = {"ams_units": [{"unit": 0, "slots": 4}, {"unit": 1, "slots": 4}]}
    assert slot_numbers({"kind": "bambu", "model": "X1C"}, two, []) == [EXTERNAL_SLOT, *range(8)]
    ht = {"ams_units": [{"unit": 0, "slots": 1}]}  # AMS HT holds one spool
    assert slot_numbers({"kind": "bambu", "model": "H2D"}, ht, []) == [EXTERNAL_SLOT, 0]
    # a spool already in a slot keeps that slot on the list
    assert slot_numbers(plain, {}, [{"slot": 2}]) == [0, 2]


def test_bambu_reports_its_ams_units():
    from app.adapters.bambu import parse_report
    ams = {"ams": [{"id": "0", "tray": [{"id": "0", "tray_type": "PLA", "tray_color": "FF0000FF"}, {"id": "1"}, {"id": "2"}, {"id": "3"}]}]}
    st = parse_report({"gcode_state": "IDLE", "ams": ams}, "P1S")
    assert st.extra["ams_units"] == [{"unit": 0, "slots": 4}]
    assert [a["type"] for a in st.extra["ams"]] == ["PLA"]


def test_place_code_shows_what_is_there(owner):
    pid = printer(owner, "finished")
    owner.post("/api/filament/places", json={"name": "Shelf A"})
    place = next(p for p in owner.get("/api/filament/places").json() if p["name"] == "Shelf A")
    here = add_spool(owner, count=2, location="Shelf A")
    other = add_spool(owner, material="PETG", color_name="Black", color_hex="#111111", location="Garage")[0]
    owner.post(f"/api/filament/spools/{other}/load", json={"printer_id": pid, "slot": 0})
    d = owner.get(f"/api/scan/places/{place['id']}").json()
    assert d["place"]["name"] == "Shelf A" and sorted(s["id"] for s in d["spools"]) == here
    assert d["elsewhere"][0]["id"] == other  # spools in a printer first: those are the ones you put back
    assert owner.get("/api/scan/places/999").status_code == 404
    # take one out into the printer, put the other back from the printer
    owner.post(f"/api/filament/spools/{here[0]}/load", json={"printer_id": pid, "slot": 0})
    owner.post("/api/filament/spools/move", json={"ids": [other], "location": "Shelf A"})
    d = owner.get(f"/api/scan/places/{place['id']}").json()
    assert sorted(s["id"] for s in d["spools"]) == sorted([here[1], other])


def test_view_only_can_scan_but_not_take(owner):
    pid = printer(owner, "finished")
    sid = add_spool(owner)[0]
    owner.post("/api/filament/places", json={"name": "Shelf A"})
    bo = person(owner, "Bo", "viewer")
    assert bo.get(f"/api/scan/printers/{pid}/fill").status_code == 200
    assert bo.get(f"/api/scan/places/{owner.get('/api/filament/places').json()[0]['id']}").status_code == 200
    assert bo.post("/api/filament/spools/move", json={"ids": [sid], "location": "Shelf A"}).status_code == 403
