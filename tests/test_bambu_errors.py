"""Bambu error codes explained in plain English and Danish."""
import json

import pytest
from fastapi.testclient import TestClient

from app.adapters import bambu_errors as be
from app.adapters.bambu import parse_report
from app.main import create_app
from app.models import Status


def test_code_formats():
    assert be.hms_code(0x07002000, 0x00020001) == "0700_2000_0002_0001"
    assert be.error_code(50348044) == "0300_400C"
    for raw in ("0700_2000_0002_0001", "HMS_0700-2000-0002-0001", "0700200000020001", "0700 2000 0002 0001"):
        assert be.normalize(raw) == "0700_2000_0002_0001"
    assert be.normalize("0300400c") == "0300_400C"
    with pytest.raises(ValueError):
        be.normalize("12345")


def test_ams_runout_names_the_slot_in_both_languages():
    a = be.explain("0702_2300_0002_0001", "P1S")
    assert a["known"] and a["severity"] == "serious" and not a["harmless"]
    assert a["en"]["title"] == "Filament ran out"
    assert a["en"]["text"] == "AMS C, slot 4 is out of filament."
    assert a["da"]["steps"][0] == "Sæt en ny rulle i AMS C, plads 4."
    assert a["link"] == "https://wiki.bambulab.com/en/p1/troubleshooting/hmscode/0702_2300_0002_0001"


def test_ams_lite_external_and_ams_ht():
    assert be.explain("1200_2100_0002_0002")["en"]["text"].startswith("AMS lite A, slot 2")
    assert be.explain("07FF_2000_0002_0001")["en"]["text"].startswith("The external spool holder")
    assert be.explain("1801_8006")["en"]["title"] == "Spool tangled or stuck"


def test_notices_are_harmless():
    for code in ("0300_400C", "0300_8013", "0500_0200_0002_0001", "0702_2300_0003_0002"):
        a = be.explain(code)
        assert a["harmless"] and a["severity"] in ("info", "warning"), code


def test_unknown_code_gets_a_part_based_explanation():
    a = be.explain("0300_FFFF_0002_0001")
    assert not a["known"] and a["en"]["title"] == "Problem with motion or heating" and a["da"]["steps"]
    assert be.explain("0705_9999_0002_0001")["da"]["text"].startswith("AMS F melder")


def test_every_rule_has_both_languages_and_no_leftover_placeholders():
    for r in be.RULES:
        for t in (r.en, r.da):
            assert t.title and t.text and t.steps, r.pattern.pattern
    for code in ("0700_2000_0002_0003", "0300_8017", "0C00_0300_0003_0008", "0300_0300_0001_0001"):
        a = be.explain(code)
        for lang in ("en", "da"):
            assert "{where}" not in json.dumps(a[lang]), code


def test_report_worst_first_and_printer_state():
    p = {"gcode_state": "PAUSE", "print_error": 0x07018011,
         "hms": [{"attr": 0x05000200, "code": 0x00020001}, {"attr": 0x07012000, "code": 0x00020001}]}
    st = parse_report(p, "X1C")
    assert st.status == Status.PAUSED and st.error == "Filament ran out"
    assert [a["code"] for a in st.alerts][-1] == "0500_0200_0002_0001"  # the harmless cloud notice last
    st = parse_report({"gcode_state": "RUNNING", "hms": [{"attr": 0x05000200, "code": 0x00020001}]})
    assert st.status == Status.PRINTING and st.error is None and len(st.alerts) == 1


def test_official_catalog(tmp_path):
    raw = {"result": 0, "data": {"device_hms": {"en": [{"ecode": "0700200000020001", "intro": "AMS A Slot 1 filament has run out."}]},
                                 "device_error": {"en": [{"ecode": "0300400C", "intro": "The task was canceled."}]}}}
    path = tmp_path / "codes.json"
    path.write_text(json.dumps(raw))
    cat = be.OfficialCatalog(path)
    assert cat.get("0300_400C") == "The task was canceled." and not cat.stale()
    be.set_catalog(cat)
    try:
        assert be.explain("0700_2000_0002_0001")["official"] == "AMS A Slot 1 filament has run out."
    finally:
        be.set_catalog(be.OfficialCatalog())


def test_explain_api(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOOLMILL_NO_DISCOVERY", "1")
    with TestClient(create_app(tmp_path)) as c:
        r = c.get("/api/bambu/explain/0700_2000_0002_0001?model=A1")
        assert r.status_code == 200 and r.json()["en"]["title"] == "Filament ran out" and "/A1/" in r.json()["link"]
        r = c.get("/api/bambu/explain/nope", headers={"X-Lang": "da"})
        assert r.status_code == 400 and r.json()["detail"].startswith("Det ligner ikke")
