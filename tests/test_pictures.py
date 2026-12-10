"""Printer pictures: model matching, parsing maker pages/shops, cache and the API."""
import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters import simulator
from app.main import create_app
from app.printerpics import catalog, fetch
from app.printerpics.fetch import og_image, search_image, shop_image, sniff

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"jpeg"


# ---------------------------------------------------------------- matching
@pytest.mark.parametrize("kind,text,key", [
    ("bambu", "P1S", "bambu-p1s"), ("bambu", "Bambu Lab P1S Combo", "bambu-p1s"), ("bambu", "A1 mini", "bambu-a1-mini"),
    ("bambu", "A1", "bambu-a1"), ("bambu", "X1C", "bambu-x1c"), ("bambu", "X1E", "bambu-x1e"), ("bambu", "P2S", "bambu-p2s"),
    ("bambu", "H2D", "bambu-h2d"), ("prusalink", "Original Prusa MK4S", "prusa-mk4s"), ("prusalink", "MK4", "prusa-mk4"),
    ("prusalink", "MINI+", "prusa-mini"), ("prusalink", "Prusa CORE One", "prusa-core-one"), ("elegoo", "Centauri Carbon", "elegoo-cc"),
    ("elegoo", "Centauri Carbon 2", "elegoo-cc2"), ("creality", "K1C", "creality-k1c"), ("creality", "K1 Max", "creality-k1-max"),
    ("creality", "K2 Plus", "creality-k2-plus"), ("anycubic", "Kobra S1 Combo", "anycubic-kobra-s1"),
])
def test_match(kind, text, key):
    assert catalog.match(text, kind).key == key


def test_no_match():
    assert catalog.match("Voron 2.4", "moonraker") is None
    assert catalog.match("", "bambu") is None
    assert catalog.match("mini", "bambu") is None  # Prusa MINI only for Prusa-style connections


def test_combo_from_ams_or_name():
    assert catalog.wants_combo("P1S Combo")
    assert catalog.wants_combo("P1S", {"ams": [{"id": 0}]})
    assert not catalog.wants_combo("P1S", {"ams": []})
    p1s = catalog.BY_KEY["bambu-p1s"]
    assert catalog.picture_key(p1s, True) == "bambu-p1s-combo"
    assert catalog.picture_key(catalog.BY_KEY["bambu-p1p"], True) == "bambu-p1p"  # no combo of a P1P


# ---------------------------------------------------------------- parsing
def test_og_image():
    html = '<head><meta name="x" content="y"><meta content="//cdn.example.com/p.jpg?v=1&amp;a=2" property="og:image"></head>'
    assert og_image(html, "https://shop.example.com/p") == "https://cdn.example.com/p.jpg?v=1&a=2"
    assert og_image("<meta name='twitter:image' content='/i.png'>", "https://a.b/c/") == "https://a.b/i.png"
    assert og_image("<p>nothing</p>", "https://a.b") is None


def test_shop_image_picks_combo_variant():
    product = {"title": "P1S", "featured_image": "//cdn.shopify.com/s/p1s.png",
               "variants": [{"title": "P1S", "featured_image": {"src": "//cdn.shopify.com/s/plain.png"}},
                            {"title": "P1S Combo", "featured_image": {"src": "//cdn.shopify.com/s/combo.png"}}]}
    assert shop_image(product, True, "https://x").startswith("https://cdn.shopify.com/s/combo.png?width=")
    assert shop_image(product, False, "https://x").startswith("https://cdn.shopify.com/s/plain.png")
    # no combo variant at all: let the next source look
    assert shop_image({"title": "P1P", "featured_image": "//cdn.shopify.com/a.png", "variants": []}, True, "https://x") is None
    assert shop_image({"title": "P1P", "featured_image": "//cdn.shopify.com/a.png", "variants": []}, False, "https://x")


def test_search_image():
    res = {"resources": {"results": {"products": [
        {"title": "K1C Nozzle kit", "image": "https://cdn.shopify.com/n.png"},
        {"title": "K1C 3D Printer Combo", "image": "https://cdn.shopify.com/combo.png"},
        {"title": "Creality K1C 3D Printer", "image": "https://cdn.shopify.com/k1c.png"}]}}}
    assert search_image(res, "K1C 3D Printer", "https://s").startswith("https://cdn.shopify.com/k1c.png")
    assert search_image(res, "K1C Combo", "https://s").startswith("https://cdn.shopify.com/combo.png")


def test_sniff():
    assert sniff(PNG) == "image/png"
    assert sniff(JPEG) == "image/jpeg"
    assert sniff(b"RIFF\0\0\0\0WEBPVP8 ") == "image/webp"
    assert sniff(b"<html>") is None


def test_fetch_tries_sources_in_order():
    calls = []

    def handler(req: httpx.Request):
        calls.append(str(req.url))
        if req.url.path == "/products/p1s.js":
            return httpx.Response(200, json={"title": "P1S", "featured_image": "https://img.test/p1s.png",
                                             "variants": [{"title": "Combo", "featured_image": {"src": "https://img.test/combo.png"}}]})
        if req.url.path == "/combo.png":
            return httpx.Response(200, content=PNG)
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            m = catalog.Model("x-p1s", "Shop", "P1S", r"p1s", (("shop", "https://shop.test", "p1s"),), "P1S Combo",
                              (("search", "https://shop.test", "P1S Combo"),))
            return await fetch.fetch_model_picture(m, True, c)

    data, ctype, url = asyncio.run(go())
    assert data == PNG and ctype == "image/png" and url == "https://img.test/combo.png"
    assert "suggest.json" in calls[0]  # the combo search was tried first, gave nothing


def test_pinned_picture_comes_first_and_page_is_the_fallback():
    calls = []

    def handler(req: httpx.Request):
        calls.append(str(req.url))
        if req.url.host == "portal.bblmw.com":
            return httpx.Response(404)  # the pinned file moved
        if req.url.path == "/en/p1":
            return httpx.Response(200, text='<meta property="og:image" content="https://img.test/p1s.png">')
        if req.url.path == "/p1s.png":
            return httpx.Response(200, content=PNG)
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await fetch.fetch_model_picture(catalog.BY_KEY["bambu-p1s"], False, c)

    data, _, url = asyncio.run(go())
    assert data == PNG and url == "https://img.test/p1s.png"
    assert calls[0].startswith("https://portal.bblmw.com/nav/product/P1S.png")


def test_every_model_has_a_source_and_unique_key():
    assert len(catalog.BY_KEY) == len(catalog.MODELS)
    for m in catalog.MODELS:
        assert m.sources, m.key
        for src in m.sources:
            assert src[0] in ("shop", "search", "page", "image"), (m.key, src)
            assert all(x.startswith("https://") for x in src[1:2]), (m.key, src)


@pytest.mark.parametrize("text,key", [
    ("Bambu Lab H2D Pro", "bambu-h2d-pro"), ("H2D", "bambu-h2d"), ("A2L", "bambu-a2l"), ("X2D", "bambu-x2d"),
    ("Prusa CORE One L", "prusa-core-one-l"), ("Creality K2 Pro", "creality-k2-pro"), ("K2", "creality-k2"),
    ("Neptune 4 Pro", "elegoo-neptune4-pro"), ("Kobra 3 Max", "anycubic-kobra-3-max"), ("Kobra 3", "anycubic-kobra-3"),
])
def test_newer_models_match(text, key):
    assert catalog.match(text, "simulator").key == key


def test_download_follows_page_to_its_picture():
    def handler(req):
        if req.url.path == "/page":
            return httpx.Response(200, text='<meta property="og:image" content="https://img.test/a.jpg">')
        return httpx.Response(200, content=JPEG)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await fetch.download_image(c, "https://shop.test/page")

    assert asyncio.run(go()) == (JPEG, "image/jpeg")


# ---------------------------------------------------------------- API
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(simulator, "TICK_S", 0.05)
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def add(client, model="P1S"):
    r = client.post("/api/printers", json={"name": "Stue", "kind": "simulator", "model": model, "config": {"speed": 60}})
    assert r.status_code == 201
    return r.json()["id"]


def view(client, pid):
    return next(p for p in client.get("/api/printers").json() if p["id"] == pid)["picture"]


def test_maker_picture_downloaded_once_and_served(client):
    svc = client.app_ref.state.pictures
    asked = []

    async def fake(model, combo):
        asked.append((model.key, combo))
        return PNG, "image/png", "https://img.test/p1s.png"

    svc.fetcher, svc.auto_download = fake, True
    a, b = add(client), add(client, "Bambu Lab P1S")
    assert view(client, a)["status"] in ("loading", "ok")
    client.portal.call(svc.wait_idle)
    pic = view(client, a)
    assert pic["status"] == "ok" and pic["source"] == "maker" and pic["name"] == "P1S" and pic["brand"] == "Bambu Lab"
    assert view(client, b)["url"]
    assert asked == [("bambu-p1s", False)]  # shared by both printers, fetched once
    r = client.get(pic["url"])
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"


def test_combo_choice_and_failures(client):
    svc = client.app_ref.state.pictures

    async def fail(model, combo):
        raise fetch.PictureError("nope")

    svc.fetcher, svc.auto_download = fail, True
    pid = add(client)
    view(client, pid)
    client.portal.call(svc.wait_idle)
    assert view(client, pid)["status"] == "failed"  # not asked again for a while
    assert client.post(f"/api/pictures/{pid}/retry").status_code == 502
    r = client.put(f"/api/pictures/{pid}", json={"combo": True}).json()
    assert r["combo"] and r["name"] == "P1S Combo"
    assert client.put(f"/api/pictures/{pid}", json={"choice": "bambu-x1c"}).json()["model"] == "bambu-x1c"
    assert client.put(f"/api/pictures/{pid}", json={"choice": "nonsense"}).status_code == 400
    assert client.put(f"/api/pictures/{pid}", json={"choice": "off"}).json()["status"] == "off"


def test_own_photo_and_switch_off(client):
    pid = add(client, "Voron 2.4")
    assert view(client, pid)["status"] == "unknown"
    assert client.put(f"/api/pictures/{pid}", json={"choice": "own"}).status_code == 400
    bad = client.post(f"/api/pictures/{pid}/photo", files={"file": ("x.txt", b"hello", "text/plain")})
    assert bad.status_code == 400
    r = client.post(f"/api/pictures/{pid}/photo", files={"file": ("me.jpg", JPEG, "image/jpeg")}).json()
    assert r["source"] == "own" and r["status"] == "ok"
    assert client.get(r["url"]).content == JPEG
    assert client.put("/api/pictures/settings", json={"official": False}).status_code == 200
    assert view(client, pid)["source"] == "own"  # own photos still show
    assert client.delete(f"/api/pictures/{pid}/photo").json()["status"] == "unknown"
    assert client.get(f"/api/pictures/{pid}/image").status_code == 404


def test_from_url(client):
    svc = client.app_ref.state.pictures
    pid = add(client)

    async def fake(url):
        if "bad" in url:
            raise fetch.PictureError("That address is not a picture")
        return PNG, "image/png"

    svc.url_fetcher = fake
    assert client.post(f"/api/pictures/{pid}/from-url", json={"url": "https://bad.test/x"}).json()["detail"] == "That address is not a picture"
    r = client.post(f"/api/pictures/{pid}/from-url", json={"url": "https://good.test/p.png"}).json()
    assert r["source"] == "url" and r["url"]


def test_removed_printer_forgets_photo(client, tmp_path):
    pid = add(client)
    client.post(f"/api/pictures/{pid}/photo", files={"file": ("me.png", PNG, "image/png")})
    assert list((tmp_path / "printer_pictures" / "own").glob(f"{pid}.*"))
    client.delete(f"/api/printers/{pid}")
    assert not list((tmp_path / "printer_pictures" / "own").glob(f"{pid}.*"))


def test_choose_another_maker_picture(client):
    svc = client.app_ref.state.pictures
    pid = add(client, "K1C")

    async def lister(model, combo):
        return ["https://img.test/a.png", "https://img.test/b.png"]

    async def fake(url):
        return JPEG, "image/jpeg"

    svc.lister, svc.url_fetcher = lister, fake
    assert client.get(f"/api/pictures/{pid}/choices").json()["images"][1] == "https://img.test/b.png"
    r = client.post(f"/api/pictures/{pid}/pick", json={"url": "https://img.test/b.png"}).json()
    assert r["source"] == "maker" and r["from"] == "https://img.test/b.png"
    assert client.get(r["url"]).content == JPEG


def test_clean_product_shots_first():
    product = {"featured_image": "//cdn.shopify.com/s/best-3d-printer-2025.jpg",
               "images": ["//cdn.shopify.com/s/best-3d-printer-2025.jpg", "//cdn.shopify.com/s/k1c-front.png"],
               "media": [{"src": "//cdn.shopify.com/s/k1c-front.png", "alt": "K1C"}], "variants": []}
    imgs = fetch.shop_images(product, "https://s")
    assert imgs[0].startswith("https://cdn.shopify.com/s/k1c-front.png") and len(imgs) == 2
    assert shop_image(product, False, "https://s").startswith("https://cdn.shopify.com/s/k1c-front.png")
    assert not fetch.is_clean("https://x/1.png", "Best 3D printer of 2025")
    assert fetch.is_clean("https://cdn.shopify.com/s/files/1/0548/P1S_combo.png?v=1700000000")


def test_models_list(client):
    r = client.get("/api/pictures/models").json()
    assert r["official"] is True
    assert any(m["key"] == "bambu-p1s" and m["combo"] == "P1S Combo" for m in r["models"])


def test_trim_cuts_empty_background():
    pil = pytest.importorskip("PIL.Image")
    import io
    im = pil.new("RGB", (400, 400), (245, 245, 245))
    im.paste((40, 40, 40), (150, 120, 250, 300))  # the "printer"
    buf = io.BytesIO()
    im.save(buf, "PNG")
    out, ctype = fetch.trim(buf.getvalue(), "image/png")
    w, h = pil.open(io.BytesIO(out)).size
    assert w == h and w < 260
    assert fetch.trim(b"not an image", "image/png") == (b"not an image", "image/png")


def test_model_picture_before_the_printer_is_added(client):
    svc = client.app_ref.state.pictures

    async def fake(model, combo):
        return PNG, "image/png", "https://img.test/p1s.png"

    svc.fetcher, svc.auto_download = fake, True
    assert client.get("/api/pictures/model", params={"model": "P1S", "kind": "bambu"}).status_code == 404  # fetching
    client.portal.call(svc.wait_idle)
    r = client.get("/api/pictures/model", params={"model": "P1S", "kind": "bambu"})
    assert r.status_code == 200 and r.content == PNG
    assert client.get("/api/pictures/model", params={"model": "nothing known"}).status_code == 404
