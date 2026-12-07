"""Guided tour: the files are served and every built-in stop has a title, a text and Danish."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def test_tour_is_served_and_wired(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOOLMILL_NO_DISCOVERY", "1")
    with TestClient(create_app(tmp_path)) as c:
        html = c.get("/").text
        assert 'id="help-btn"' in html and "/static/tour.css" in html
        assert c.get("/static/tour.js").status_code == 200
        assert c.get("/static/lang/da/tour.js").status_code == 200


def test_every_stop_has_a_title_and_a_text():
    src = (STATIC / "tour.js").read_text()
    stops = re.split(r"registerTourStep\(\{", src.split("// ---- built-in stops")[1])[1:]
    assert len(stops) >= 15
    ids = [re.search(r'id: "([\w-]+)"', s).group(1) for s in stops]
    assert len(ids) == len(set(ids))
    assert ids[0] == "welcome" and ids[-1] == "done"
    for s in stops:
        assert "title: () => t(" in s and "text:" in s, s[:60]
