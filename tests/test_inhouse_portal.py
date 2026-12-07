"""The request page for colleagues: switch it off (only the print room uses Spoolmill) and give it the company's look."""
import struct
import zlib

from tests.test_inhouse import client, dept, login, person  # noqa: F401  (fixture)


def png(w=4, h=2, rgb=(31, 111, 235)) -> bytes:
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_switch_off_closes_the_request_page_but_not_the_print_room(client):
    d = dept(client)
    person(client, department_id=d["id"])
    assert client.get("/api/inhouse/settings").json()["portal"] is True
    login(client)
    assert client.get("/api/inhouse/portal/requests").status_code == 200

    r = client.put("/api/inhouse/settings", json={"portal": False})
    assert r.status_code == 200 and r.json()["portal"] is False
    assert client.get("/api/settings").json()["inhouse.portal"] is False  # the browser hides the links from this

    # The page, its info and every portal call are closed, also for a colleague who was logged in.
    page = client.get("/request")
    assert page.status_code == 404 and "not available" in page.text and "Fabrikken" not in page.text
    assert client.get("/api/inhouse/portal/info").json() == {"enabled": False}
    assert client.get("/api/inhouse/portal/requests").status_code == 404
    assert client.post("/api/inhouse/portal/login", json={"login": "ole", "password": "hemmelig1"}).status_code == 404

    # The print room works as before: it adds requests itself.
    r = client.post("/api/inhouse/requests", json={"title": "Holder", "qty": 1, "department_id": d["id"], "requester": "Ole"})
    assert r.status_code == 201, r.text
    assert client.get("/api/inhouse/requests").status_code == 200

    client.put("/api/inhouse/settings", json={"portal": True})
    assert client.get("/request").status_code == 200
    assert client.get("/api/inhouse/portal/info").json()["enabled"] is True


def test_name_welcome_and_colour(client):
    r = client.put("/api/inhouse/settings", json={"portal_name": "  Acme   Print room ", "portal_welcome": "Order parts here",
                                                  "portal_accent": "#1F6FEB"})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["portal_name"] == "Acme Print room" and st["portal_accent"] == "#1f6feb"
    info = client.get("/api/inhouse/portal/info").json()
    assert info["name"] == "Acme Print room"
    assert info["brand"] == {"name": "Acme Print room", "welcome": "Order parts here", "accent": "#1f6feb", "logo": ""}
    assert client.put("/api/inhouse/settings", json={"portal_accent": "red"}).status_code == 400
    assert client.put("/api/inhouse/settings", json={"portal_accent": "#12345g"}).status_code == 400
    # Empty: back to the app's name and Spoolmill's colour.
    client.put("/api/inhouse/settings", json={"portal_name": "", "portal_accent": ""})
    info = client.get("/api/inhouse/portal/info").json()
    assert info["name"] == "Fabrikken" and info["brand"]["accent"] == ""


def test_logo_upload_lives_in_the_data_folder(client, tmp_path):
    r = client.post("/api/inhouse/logo", files={"file": ("logo.png", png(), "image/png")})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["logo"].startswith("/api/inhouse/logo?v=")
    stored = list((tmp_path / "inhouse" / "brand").glob("logo.*"))
    assert len(stored) == 1  # inside the data folder, so backups include it

    info = client.get("/api/inhouse/portal/info").json()
    assert info["brand"]["logo"].startswith("/api/inhouse/portal/logo?v=")
    pub = client.get(info["brand"]["logo"])
    assert pub.status_code == 200 and pub.content[:4] == b"\x89PNG"
    assert pub.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/inhouse/logo").status_code == 200

    # A setting can't point the logo somewhere else.
    client.put("/api/inhouse/settings", json={"portal_logo": "../../secret"})
    assert client.get("/api/inhouse/settings").json()["portal_logo"].startswith("logo.")

    # Switched off: the colleagues' copy is closed; the print room still sees it (for the preview).
    client.put("/api/inhouse/settings", json={"portal": False})
    assert client.get("/api/inhouse/portal/logo").status_code == 404
    assert client.get("/api/inhouse/logo").status_code == 200
    client.put("/api/inhouse/settings", json={"portal": True})

    bad = client.post("/api/inhouse/logo", files={"file": ("logo.svg", b"<svg onload='alert(1)'/>", "image/svg+xml")})
    assert bad.status_code == 400
    big = client.post("/api/inhouse/logo", files={"file": ("big.png", b"\x89PNG\r\n\x1a\n" + b"0" * (3 * 1024 * 1024 + 10), "image/png")})
    assert big.status_code == 413

    r = client.delete("/api/inhouse/logo")
    assert r.status_code == 200 and r.json()["logo"] == ""
    assert not list((tmp_path / "inhouse" / "brand").glob("logo.*"))
    assert client.get("/api/inhouse/portal/logo").status_code == 404


def test_logo_is_in_the_backup(client, tmp_path):
    import zipfile
    client.post("/api/inhouse/logo", files={"file": ("logo.png", png(), "image/png")})
    r = client.post("/api/system/backups", json={"kind": "manual", "include_files": True})
    assert r.status_code == 201, r.text
    zips = sorted((tmp_path / "backups").glob("*.zip"))
    names = zipfile.ZipFile(zips[-1]).namelist()
    assert any(n.endswith("inhouse/brand/logo.png") for n in names), names
