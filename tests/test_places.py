"""Places inside places (Garage › Shelf A › Top): stored as the whole path, on the list and on the spools."""
import pytest
from fastapi.testclient import TestClient

from app.filament.catalog import clean_place
from app.main import create_app

S = " › "


@pytest.fixture()
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        yield c


def add_spool(client, **kw):
    body = {"material": "PLA", "color_name": "Red", "color_hex": "#ff0000", "net_weight_g": 1000, **kw}
    r = client.post("/api/filament/spools", json=body)
    assert r.status_code == 201, r.text
    return r.json()[0]


def places(client):
    return client.get("/api/filament/places").json()


def test_clean_place():
    assert clean_place(" Garage >Shelf A ›  Top ") == f"Garage{S}Shelf A{S}Top"
    assert clean_place("A > B > C > D") == f"A{S}B{S}C"
    assert clean_place("") == ""


def test_places_inside_places(client):
    client.post("/api/filament/places", json={"name": "Garage"})
    client.post("/api/filament/places", json={"name": "Shelf A", "parent": "Garage"})
    client.post("/api/filament/places", json={"name": "Top", "parent": f"Garage{S}Shelf A"})
    client.post("/api/filament/places", json={"name": "Dry box"})
    # the same name can sit on two shelves
    client.post("/api/filament/places", json={"name": "Top", "parent": "Dry box"})
    a = add_spool(client, location=f"Garage{S}Shelf A{S}Top")
    add_spool(client, location=f"Garage{S}Shelf A")
    ps = places(client)
    assert [(p["name"], p["depth"]) for p in ps] == [
        ("Garage", 0), (f"Garage{S}Shelf A", 1), (f"Garage{S}Shelf A{S}Top", 2), ("Dry box", 0), (f"Dry box{S}Top", 1)]
    g = ps[0]
    assert g["leaf"] == "Garage" and g["spools"] == 0 and g["total_spools"] == 2 and g["total_grams"] == 2000
    assert ps[2]["parent"] == f"Garage{S}Shelf A" and ps[2]["leaf"] == "Top"
    # a fourth level is refused
    r = client.post("/api/filament/places", json={"name": "Box", "parent": f"Garage{S}Shelf A{S}Top"})
    assert r.status_code == 400
    # renaming the shelf renames what is inside it, also on the spools
    client.put("/api/filament/places/rename", json={"old": f"Garage{S}Shelf A", "new": "Shelf B"})
    assert client.get(f"/api/filament/spools/{a['id']}").json()["location"] == f"Garage{S}Shelf B{S}Top"
    assert f"Garage{S}Shelf B{S}Top" in [p["name"] for p in places(client)]


def test_move_a_place_and_delete(client):
    client.post("/api/filament/places", json={"name": "Shelf", "parent": "Garage"})   # makes Garage too
    client.post("/api/filament/places", json={"name": "Office"})
    s = add_spool(client, location=f"Garage{S}Shelf")
    # move the shelf to the office
    r = client.put("/api/filament/places/rename", json={"old": f"Garage{S}Shelf", "new": "Shelf", "parent": "Office"})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/filament/spools/{s['id']}").json()["location"] == f"Office{S}Shelf"
    # a place can't go inside itself
    r = client.put("/api/filament/places/rename", json={"old": "Office", "new": "X", "parent": f"Office{S}Shelf"})
    assert r.status_code == 400
    # and to the top level
    client.put("/api/filament/places/rename", json={"old": f"Office{S}Shelf", "new": "Shelf", "parent": ""})
    assert client.get(f"/api/filament/spools/{s['id']}").json()["location"] == "Shelf"
    # deleting a place: its spools go to the place it sat in
    client.post("/api/filament/spools/move", json={"ids": [s["id"]], "location": f"Office > Drawer"})
    assert client.get(f"/api/filament/spools/{s['id']}").json()["location"] == f"Office{S}Drawer"
    client.delete("/api/filament/places", params={"name": f"Office{S}Drawer"})
    assert client.get(f"/api/filament/spools/{s['id']}").json()["location"] == "Office"
    client.delete("/api/filament/places", params={"name": "Office"})
    assert client.get(f"/api/filament/spools/{s['id']}").json()["location"] == ""
    assert "Office" not in [p["name"] for p in places(client)]


def test_spoolman_api_sees_the_whole_path(client):
    add_spool(client, location="Garage > Shelf")
    key = client.post("/api/filament/connect").json()
    locs = client.get(key["path"] + "/api/v1/location").json()
    assert f"Garage{S}Shelf" in locs


def test_places_are_optional(client):
    """One shared stock by default; turned on in Filament settings, or on its own when places are already in use."""
    assert client.get("/api/filament/settings").json()["places"] is False
    add_spool(client)
    assert client.get("/api/filament/overview").json()["settings"]["places"] is False
    client.put("/api/filament/settings", json={"places": True})
    assert client.get("/api/filament/settings").json()["places"] is True
    client.put("/api/filament/settings", json={"places": False})
    client.post("/api/filament/places", json={"name": "Shelf"})
    assert client.get("/api/filament/settings").json()["places"] is False  # the owner's choice wins


def test_an_install_with_places_keeps_them(client):
    add_spool(client, location="Shelf A")
    assert client.get("/api/filament/settings").json()["places"] is True
