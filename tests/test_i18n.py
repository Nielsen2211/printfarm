"""Language: English is the source language, Danish the second. These tests keep the two in step."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.i18n import set_default_language, tr
from app.main import create_app

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
T_CALL = re.compile(r'\bt\(\s*("(?:[^"\\\n]|\\.)*")')
ENTRY = re.compile(r'^\s*("(?:[^"\\\n]|\\.)*"):\s*("(?:[^"\\\n]|\\.)*"),\s*$', re.M)
# Texts that are the same in Danish (names, units, loan words).
SAME_IN_DANISH = {
    "Offline", "Printer", "Status", "Model", "Type", "Filament", "Hobby", "Normal", "Access Code", "Print farm",
    "Plan", "Print", "Fr", "Start", "Pause", "Bambu Lab", "Klipper", "OctoPrint", "Prusa", "Server", "Webhook",
    "User key", "Label", "Deadline", "Minimum", "min", "min.", "offline", "printer", "print", "filament", "Transparent",
    "Orange", "Pink", "Beige", "Produktion", "Track & trace", "Telegram", "Pushover", "Discord", "Spoolmill", "Note",
    "Total", "Plates", "Pcs per plate", "Bot token", "1 printer", "Diameter (mm)", "Hold", "Printer offline", "Program",
    "Send test", "Start print", "Stop print", "d", "deadline", "minimum {n}",
}


def js_files():
    return [p for p in STATIC.rglob("*.js") if "lang" not in p.parts and "vendor" not in p.parts]


def danish():
    out = {}
    for p in (STATIC / "lang" / "da").glob("*.js"):
        for k, v in ENTRY.findall(p.read_text()):
            out[json.loads(k)] = json.loads(v)
    return out


def test_source_texts_are_english():
    """No Danish letters inside t(): Danish belongs in static/lang/da/."""
    bad = [(p.name, s) for p in js_files() for s in T_CALL.findall(p.read_text()) if re.search("[æøåÆØÅ]", s)]
    assert not bad, bad


def test_every_text_has_danish():
    da = danish()
    missing = sorted({json.loads(s) for p in js_files() for s in T_CALL.findall(p.read_text())}
                     - set(da) - SAME_IN_DANISH)
    assert not missing, f"add these to static/lang/da/<feature>.js: {missing}"


def test_one_danish_text_per_english_text():
    """All feature dictionaries share one table, so the same English text with two Danish texts
    shows whichever file loaded last. Give texts with another meaning their own English text."""
    seen, clashes = {}, []
    for p in sorted((STATIC / "lang" / "da").glob("*.js")):
        for k, v in ENTRY.findall(p.read_text()):
            k, v = json.loads(k), json.loads(v)
            if k in seen and seen[k][1] != v:
                clashes.append((k, seen[k], (p.name, v)))
            seen.setdefault(k, (p.name, v))
    assert not clashes, clashes


def test_placeholders_match():
    for en, dk in danish().items():
        assert sorted(re.findall(r"\{\w+\}", en)) == sorted(re.findall(r"\{\w+\}", dk)), en


def test_tr_formats_and_falls_back():
    set_default_language("en")
    assert tr("Printer not found") == "Printer not found"
    assert tr("Printer not found", lang="da") == "Printeren findes ikke"
    assert tr("Not in any dictionary {x}", lang="da", x=1) == "Not in any dictionary 1"
    assert tr("{name} started on {printer}", lang="da", name="Krog", printer="P1S") == "Krog startet på P1S"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOOLMILL_NO_DISCOVERY", "1")
    with TestClient(create_app(tmp_path)) as c:
        yield c
    set_default_language("en")


def test_errors_follow_the_browser_language(client):
    r = client.post("/api/printers/999/clear-plate")
    assert "doesn't exist" in r.json()["detail"]
    r = client.post("/api/printers/999/clear-plate", headers={"X-Lang": "da"})
    assert r.json()["detail"] == "Printeren er slået fra eller findes ikke"


def test_language_setting_drives_background_texts(client):
    assert client.get("/api/settings").json()["language"] == "en"
    client.put("/api/settings", json={"language": "da"})
    assert tr("Printer not found") == "Printeren findes ikke"
    client.put("/api/settings", json={"language": "en"})
    assert tr("Printer not found") == "Printer not found"
