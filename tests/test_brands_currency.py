"""The brand list in the add-spool form (your brands + the community database) and the one app-wide currency."""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import currency
from app.main import create_app

SAMPLE = Path(__file__).parent / "data" / "filament_db_sample.json"


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "filament_db").mkdir()
    shutil.copy(SAMPLE, tmp_path / "filament_db" / "filaments.json")
    with TestClient(create_app(tmp_path)) as c:
        yield c


def add_spool(client, **kw):
    body = {"material": "PLA", "color_name": "Red", "color_hex": "#ff0000", "price": 200, "net_weight_g": 1000, **kw}
    r = client.post("/api/filament/spools", json=body)
    assert r.status_code == 201, r.text
    return r.json()[0]


# ---------------------------------------------------------------- brands
def test_brands_yours_first_then_the_database(client):
    add_spool(client, brand="Sunlu", count=2)
    add_spool(client, brand="Polymaker")
    makers = client.get("/api/filament/makers").json()["makers"]
    names = [m["name"] for m in makers]
    assert names[:2] == ["Sunlu", "Polymaker"]          # yours, most spools first
    assert makers[0]["own"] and makers[0]["spools"] == 2
    assert {"Bambu Lab", "Prusament", "eSUN"} <= set(names[2:])
    assert names.count("Polymaker") == 1                 # not twice when it is in both


def test_brand_info_fills_in_the_form(client):
    info = client.get("/api/filament/makers/info", params={"name": "bambu lab"}).json()
    assert set(info["materials"]) == {"PLA", "PETG"}
    assert info["diameter"] == 1.75
    add_spool(client, brand="Bambu Lab", material="PETG", net_weight_g=750, empty_spool_g=200)
    last = client.get("/api/filament/makers/info", params={"name": "Bambu Lab"}).json()["last"]
    assert last["material"] == "PETG" and last["net_weight_g"] == 750 and last["empty_spool_g"] == 200
    assert client.get("/api/filament/makers/info", params={"name": "Nobody"}).json() == {"materials": []}


# ---------------------------------------------------------------- currency
def test_old_installs_keep_kr(client):
    s = client.get("/api/settings").json()
    assert s["currency"] == "DKK" and s["currency_symbol"] == "kr" and not s["currency_set"]
    assert client.get("/api/filament/settings").json()["currency"] == "kr"


def test_one_currency_everywhere(client):
    r = client.put("/api/settings", json={"currency": "EUR"}).json()
    assert r["currency"] == "EUR" and r["currency_symbol"] == "€" and r["currency_set"]
    assert client.get("/api/filament/settings").json()["currency"] == "€"
    assert client.get("/api/stats/summary").json()["currency"] == "€"
    assert client.get("/api/business/settings").json()["currency"] == "€"
    # changing it from Filament or Business settings changes the same one
    client.put("/api/filament/settings", json={"currency": "SEK"})
    assert client.get("/api/settings").json()["currency"] == "SEK"
    client.put("/api/business/settings", json={"currency": "USD"})
    assert client.get("/api/filament/settings").json()["currency"] == "$"


def test_old_free_text_currency_is_understood(client):
    client.app.state.settings.set("filament.currency", "€")
    assert client.get("/api/settings").json()["currency"] == "EUR"


def test_symbol_side():
    assert currency.fmt("12,50", "kr") == "12,50 kr"
    assert currency.fmt("12.50", "$") == "$12.50"
    assert currency.fmt("-3.00", "£") == "-£3.00"
    assert currency.from_text("kr") == "DKK" and currency.from_text("usd") == "USD" and currency.from_text("XYZ") == "XYZ"


def test_known_brands_without_doubles(client):
    add_spool(client, brand="BambuLab")
    names = [m["name"] for m in client.get("/api/filament/makers").json()["makers"]]
    assert "3DXTech" in names and "Hatchbox" in names
    assert "Bambu Lab" not in names                # same brand as your "BambuLab"
    assert len({n.lower().replace(" ", "") for n in names}) == len(names)


@pytest.mark.parametrize("q", ["Bambulab", "bambu-lab", "BAMBU LAB", "bambo lab"])
def test_find_your_filament_forgives(client, q):
    hits = client.get("/api/filament/search", params={"q": q}).json()["db"]
    assert hits and all(h["maker"] == "Bambu Lab" for h in hits)


def test_own_types_found_the_same_way(client):
    add_spool(client, brand="Bambu Lab", material="PLA", color_name="Jade White")
    own = client.get("/api/filament/search", params={"q": "bambulab jade"}).json()["own"]
    assert own and own[0]["color_name"] == "Jade White"
