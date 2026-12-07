"""The app's logo (app/brand): own company logo, else the request page's or the quotes' logo."""
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_inhouse_portal import png

PW = "hemmeligt-ord-1"


def make(tmp_path):
    return TestClient(create_app(tmp_path))


def test_no_logo_means_printfarms_mark(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/brand/public").json() == {"logo": "", "source": ""}
        assert c.get("/api/brand/image").status_code == 404


def test_own_logo_is_used_and_stored_in_the_data_folder(tmp_path):
    with make(tmp_path) as c:
        r = c.post("/api/brand/logo", files={"file": ("logo.png", png(), "image/png")})
        assert r.status_code == 200, r.text
        st = r.json()
        assert st["source"] == "own" and st["logo"].startswith("/api/brand/image?v=")
        assert list((tmp_path / "brand").glob("logo.*"))
        img = c.get(st["logo"])
        assert img.status_code == 200 and img.content.startswith(b"\x89PNG")
        assert c.delete("/api/brand/logo").json() == {"logo": "", "source": ""}
        assert not list((tmp_path / "brand").glob("logo.*"))


def test_not_a_picture_is_refused(tmp_path):
    with make(tmp_path) as c:
        r = c.post("/api/brand/logo", files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")})
        assert r.status_code == 400


def test_falls_back_to_request_page_then_quotes_logo(tmp_path):
    with make(tmp_path) as c:
        c.put("/api/settings", json={"modules.business": True, "modules.inhouse": True})
        assert c.post("/api/business/sales/logo", files={"file": ("l.png", png(), "image/png")}).status_code == 200
        assert c.get("/api/brand").json()["source"] == "quotes"
        assert c.post("/api/inhouse/logo", files={"file": ("l.png", png(rgb=(1, 2, 3)), "image/png")}).status_code == 200
        assert c.get("/api/brand").json()["source"] == "request"
        c.post("/api/brand/logo", files={"file": ("l.png", png(), "image/png")})
        assert c.get("/api/brand").json()["source"] == "own"


def test_login_screen_can_see_the_logo_but_not_change_it(tmp_path):
    with make(tmp_path) as c:
        c.post("/api/brand/logo", files={"file": ("l.png", png(), "image/png")})
        assert c.post("/api/auth/password", json={"new": PW}).status_code == 200
        c.cookies.clear()
        st = c.get("/api/brand/public").json()
        assert st["source"] == "own"
        assert c.get(st["logo"]).status_code == 200
        assert c.get("/api/brand").status_code == 401
        assert c.post("/api/brand/logo", files={"file": ("l.png", png(), "image/png")}).status_code == 401
        assert c.delete("/api/brand/logo").status_code == 401
        assert c.post("/api/brand/image").status_code in (401, 405)
