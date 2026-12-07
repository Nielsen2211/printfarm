"""Library search, filters, sorting, tags, subfolders, bulk edit and file types."""
import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import create_app
from app.queue.library import Library, clean_folder, clean_tags
from app.queue.search import Matcher, distance, index_text, normalize, words
from tests.queue_samples import bambu_gcode, prusa_gcode


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def up(client, name, folder="", raw=None, **kw):
    data = raw if raw is not None else bambu_gcode(**kw)
    r = client.post("/api/library/files", files=[("files", (name, data))], data={"folder": folder})
    assert r.status_code == 201, r.text
    return r.json()[0]


def names(r):
    return [f["name"] for f in (r["items"] if isinstance(r, dict) else r)]


# ---------------------------------------------------------------- pure search
def test_normalize_and_words():
    assert normalize("Vægkrog_STOR-2.0 (Å)") == "vaegkrog stor 2 0 a"
    assert "20" in words("m3x20") and "m" in words("m3x20")
    assert distance("krog", "korg", 1) == 1 and distance("krog", "kasse", 1) == 2


def test_matcher_typos_order_and_exclude():
    docs = {1: index_text("Vægkrog stor", "kroge", "Hjem/Gang", "4 stk til jakker", "PLA"),
            2: index_text("Benchy", "benchy", "", "", "PETG"),
            3: index_text("Kabelholder M3x20", "", "Værksted", "", "")}
    vocab = set()
    for t in docs.values():
        vocab.update(words(t.replace("\x1f", " ")))

    def hits(q):
        m = Matcher(q, vocab)
        return sorted(k for k, t in docs.items() if m.score(t) is not None)

    assert hits("krog") == [1]                # part of a word
    assert hits("vægkorg") == [1]             # swapped letters
    assert hits("bechny") == [2]              # two typos in a long word
    assert hits("holdr") == [3]               # typo inside a compound word
    assert hits("jakker stor") == [1]         # words in any order, notes count
    assert hits("stor -jakker") == []         # -word leaves out
    assert hits("petg") == [2]                # filament type
    assert hits("værksted") == [3]            # folder
    assert hits("xyz") == []
    m = Matcher("benchy", vocab)
    assert m.score(docs[2]) > (Matcher("petg", vocab).score(docs[2]) or 0)   # name ranks above the rest


def test_clean_folder_and_tags():
    assert clean_folder(" Kunder / Ole/ ") == "Kunder/Ole"
    assert clean_folder("a\\b") == "a/b"
    assert clean_tags("gave, #Jul ,gave,  ") == ["gave", "Jul"]


# ---------------------------------------------------------------- API
def test_search_filters_sort_and_paging(client):
    a = up(client, "Vægkrog_stor.gcode", "Hjem/Gang", time="2h 0m 0s", grams=30, ftype="PLA", color="#FF0000")
    b = up(client, "Benchy.gcode", "Hjem", time="40m 0s", grams=12, ftype="PETG", color="#00AE42", model="Bambu Lab X1C")
    c = up(client, "Kabelholder.gcode", "Værksted", time="13h 0m 0s", grams=200, ftype="PLA", color="#0000FF")
    s = lambda **p: client.get("/api/library/search", params=p).json()  # noqa: E731

    assert s()["total"] == 3
    assert names(s(q="vægkorg")) == ["Vægkrog stor"]
    assert names(s(q="bechny")) == ["Benchy"]
    # folders: a parent folder shows its subfolders too, unless sub=false
    assert sorted(names(s(folder="Hjem"))) == ["Benchy", "Vægkrog stor"]
    assert names(s(folder="Hjem", sub="false")) == ["Benchy"]
    assert names(s(folder="")) == []
    # filament type, colour, printer model, print time
    assert sorted(names(s(type="PLA"))) == ["Kabelholder", "Vægkrog stor"]
    assert sorted(names(s(type=["PETG", "ABS"]))) == ["Benchy"]
    assert names(s(color="#EE1010")) == ["Vægkrog stor"]
    assert names(s(model="Bambu Lab X1C")) == ["Benchy"]
    assert names(s(time="short")) == ["Benchy"] and names(s(time="xlong")) == ["Kabelholder"]
    # sorting
    assert names(s(sort="name")) == ["Benchy", "Kabelholder", "Vægkrog stor"]
    assert names(s(sort="time_desc"))[0] == "Kabelholder"
    assert names(s(sort="filament")) == ["Benchy", "Vægkrog stor", "Kabelholder"]
    assert s(q="krog")["sort"] == "relevance" and s()["sort"] == "recent"
    # paging
    p1, p2 = s(sort="name", limit=2), s(sort="name", limit=2, offset=2)
    assert names(p1) == ["Benchy", "Kabelholder"] and names(p2) == ["Vægkrog stor"] and p1["total"] == 3
    # the old list endpoint takes the same filters and still returns a plain list
    assert names(client.get("/api/library/files", params={"q": "kabel"}).json()) == ["Kabelholder"]

    f = client.get("/api/library/facets").json()
    assert f["total"] == 3 and f["no_folder"] == 0
    assert {x["path"]: x["count"] for x in f["folders"]} == {"Hjem": 2, "Hjem/Gang": 1, "Værksted": 1}
    assert {x["value"] for x in f["types"]} == {"PLA", "PETG"}
    assert len(f["colors"]) == 3 and f["models"][0]["count"] >= 1
    assert client.get("/api/library/folders").json() == ["Hjem", "Hjem/Gang", "Værksted"]
    assert a and b and c


def test_tags_bulk_and_folder_rename(client):
    a = up(client, "Krog.gcode", time="1h 0m 0s")
    b = up(client, "Skilt.gcode", time="2h 0m 0s")
    r = client.patch(f"/api/library/files/{a['id']}", json={"tags": ["Gave", "jul", "gave"], "folder": "Kunder / Ole"})
    assert r.json()["tags"] == ["Gave", "jul"] and r.json()["folder"] == "Kunder/Ole"
    s = lambda **p: client.get("/api/library/search", params=p).json()  # noqa: E731
    assert names(s(tag="gave")) == ["Krog"]
    assert names(s(q="jul")) == ["Krog"]                    # tags are searchable

    ids = [a["id"], b["id"]]
    assert client.post("/api/library/bulk", json={"ids": ids, "action": "add_tags", "tags": ["Ordre 12"]}).json()["done"] == 2
    assert sorted(names(s(tag="ordre 12"))) == ["Krog", "Skilt"]
    assert names(s(tag=["ordre 12", "gave"])) == ["Krog"]   # every tag must be there
    client.post("/api/library/bulk", json={"ids": [a["id"]], "action": "remove_tags", "tags": ["gave"]})
    assert client.get(f"/api/library/files/{a['id']}").json()["tags"] == ["jul", "Ordre 12"]
    assert client.post("/api/library/bulk", json={"ids": ids, "action": "move", "folder": "Kunder/Ole"}).json()["done"] == 2
    assert {x["value"]: x["count"] for x in client.get("/api/library/facets").json()["tags"]} == {"jul": 1, "Ordre 12": 2}

    assert client.post("/api/library/folders/rename", json={"old": "Kunder", "new": "Ordrer/Kunder"}).json()["moved"] == 2
    assert client.get("/api/library/folders").json() == ["Ordrer", "Ordrer/Kunder", "Ordrer/Kunder/Ole"]
    assert names(s(q="ordrer")) and names(s(folder="Ordrer")) != []

    assert client.post("/api/library/bulk", json={"ids": ids, "action": "nope"}).status_code == 400
    r = client.post("/api/library/bulk", json={"ids": ids, "action": "delete"}).json()
    assert r == {"done": 2, "skipped": []}
    assert s()["total"] == 0 and client.get("/api/library/facets").json()["tags"] == []


def test_bulk_delete_skips_queued_files(client):
    a = up(client, "Krog.gcode")
    client.put("/api/queue/settings", json={"auto": False})
    assert client.post("/api/queue/items", json={"file_id": a["id"], "held": True}).status_code == 201
    r = client.post("/api/library/bulk", json={"ids": [a["id"]], "action": "delete"}).json()
    assert r["done"] == 0 and r["skipped"][0]["id"] == a["id"]
    assert client.post("/api/library/bulk", json={"ids": [a["id"]], "action": "delete", "force": True}).json()["done"] == 1


def test_file_types(client):
    # .gco and .g are G-code: stored as .gcode, so every printer takes them
    f = up(client, "Old_part.gco", raw=prusa_gcode())
    assert f["ext"] == ".gcode" and f["filename"] == "Old_part.gcode" and f["name"] == "Old part"
    assert client.get(f"/api/library/files/{f['id']}/download").status_code == 200
    g = up(client, "x.g", raw=b"; made by hand\nG28\n")
    assert g["ext"] == ".gcode"
    # a 3D model is kept for slicing in the app; one OrcaSlicer can't read gets a clear message
    m = up(client, "Krog.stl", raw=b"solid krog")
    assert m["ext"] == ".stl" and m["sliced"] is False and m["name"] == "Krog"
    r = client.post("/api/library/files", files=[("files", ("Krog.blend", b"x"))])
    assert r.status_code == 400 and "sliced" in r.json()["detail"]
    r = client.post("/api/library/files", files=[("files", ("x.txt", b"hej"))])
    assert r.status_code == 400 and ".bgcode" in r.json()["detail"]
    assert client.get("/api/library/search", params={"ext": "gco"}).json()["total"] == 2
    assert client.get("/api/library/search", params={"sliced": False}).json()["total"] == 1


def test_upgrade_of_files_from_before(tmp_path):
    """Files added before this version: .gco renamed to .gcode, search columns filled."""
    db = Database(tmp_path / "x.db")
    lib = Library(db, tmp_path / "library")
    fid = db.execute("INSERT INTO library_files (name, filename, ext, size, sha256, meta, created_at)"
                     " VALUES ('Gammel krog', 'gammel.gco', '.gco', 4, 'x', ?, 1)",
                     ('{"plates": [{"index": 1, "filaments": [{"type": "PETG", "color": "#00FF00"}]}]}',))
    (tmp_path / "library" / "files" / str(fid)).mkdir(parents=True)
    (tmp_path / "library" / "files" / str(fid) / "gammel.gco").write_text("G28\n")
    lib = Library(db, tmp_path / "library")
    f = lib.get(fid)
    assert f["filename"] == "gammel.gcode" and f["ext"] == ".gcode" and lib.path(f).exists()
    assert names(lib.search("gamel krog")) == ["Gammel krog"]
    assert names(lib.search(types=["petg"])) == ["Gammel krog"]


def test_ids_for_select_all(client):
    a, b = up(client, "Krog.gcode", time="1h 0m 0s"), up(client, "Skilt.gcode", time="2h 0m 0s")
    r = client.get("/api/library/ids", params={"q": "krog"}).json()
    assert r["ids"] == [a["id"]] and r["total"] == 1
    assert sorted(client.get("/api/library/ids").json()["ids"]) == sorted([a["id"], b["id"]])
