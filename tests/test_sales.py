"""Price calculator, quotes, invoices, credit notes, the PDF and the hobby -> business upgrade."""
import struct
import zlib
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app.business import pdf, pricing
from app.business.docpdf import fmt_money
from app.main import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.put("/api/business/settings", json={"enabled": True, "sender": {"name": "Print ApS", "city": "Aarhus"}})
        yield c


def make_png(w, h, rows, ctype=6, filters=(0, 1, 2, 3, 4), palette=b""):
    """A PNG written by hand (no Pillow in CI), each row with one of ``filters`` (encoded properly)."""
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    out, prev = b"", bytes(w * ch)
    for y, row in enumerate(rows):
        f = filters[y % len(filters)]
        enc = bytearray()
        for x, v in enumerate(row):
            a = row[x - ch] if x >= ch else 0
            b = prev[x]
            c = prev[x - ch] if x >= ch else 0
            pred = {0: 0, 1: a, 2: b, 3: (a + b) >> 1, 4: pdf._paeth(a, b, c)}[f]
            enc.append((v - pred) & 0xFF)
        out += bytes([f]) + bytes(enc)
        prev = row

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
            + (chunk(b"PLTE", palette) if palette else b"") + chunk(b"IDAT", zlib.compress(out)) + chunk(b"IEND", b""))


def lines():
    return [{"description": "Nøglering med logo", "qty": 100, "unit_price": 18.4, "cost": 9.2,
             "calc": {"units_per_plate": 10, "plate_minutes": 180, "filament_g": 250}},
            {"description": "Design", "qty": 1.5, "unit": "hours", "unit_price": 400}]


def quote(c, **kw):
    r = c.post("/api/business/docs", json={"kind": "quote", "company": "Firma A/S", "customer": "Ole", "lines": lines(), **kw})
    assert r.status_code == 201, r.text
    return r.json()


# ---- calculator (pure) -------------------------------------------------
def test_calculate_breakdown_and_vat():
    rates = pricing.Rates(hourly_rate=300, machine_per_hour=3, setup_minutes_per_plate=5, failure_pct=10,
                          markup_pct=40, vat_pct=25, round_to=1, kwh_price=2.5, printer_watts=120)
    r = pricing.calculate(pricing.Job(qty=100, units_per_plate=10, plate_minutes=180, filament_g=250,
                                      price_per_kg=150, extra_per_unit=2), rates)
    parts = {b["key"]: b["amount"] for b in r["breakdown"]}
    assert parts["filament"] == 375 and parts["energy"] == 9 and parts["machine"] == 90
    assert parts["failures"] == pytest.approx(47.4) and parts["labour"] == 250 and parts["extras"] == 200
    assert r["plates"] == 10 and r["print_hours"] == 30
    assert r["cost"] == pytest.approx(971.4)
    assert r["unit_price"] == 14  # 9.714 * 1.4 = 13.6 -> rounded up to 14
    assert r["total"] == 1400 and r["vat"] == 350 and r["total_incl_vat"] == 1750
    assert any(t["current"] and t["qty"] == 100 for t in r["tiers"])
    # more pieces: cheaper per piece because of the fixed plate time
    unit = {t["qty"]: t["unit_price"] for t in r["tiers"]}
    assert unit[1] >= unit[10] >= unit[1000]


def test_private_rounds_incl_vat_and_minimum_price():
    rates = pricing.Rates(round_to=5, vat_pct=25, min_price=0)
    r = pricing.calculate(pricing.Job(qty=1, plate_minutes=60, filament_g=30, private=True), rates)
    assert r["unit_price_incl_vat"] % 5 == 0
    rates.min_price = 500
    r = pricing.calculate(pricing.Job(qty=1, plate_minutes=60, filament_g=30), rates)
    assert r["total"] == 500 and r["min_price_applied"]


def test_partial_last_plate_counts_hand_time_per_plate():
    rates = pricing.Rates(hourly_rate=60, setup_minutes_per_plate=10, failure_pct=0, markup_pct=0, round_to=0,
                          machine_per_hour=0, kwh_price=0)
    r = pricing.calculate(pricing.Job(qty=11, units_per_plate=10, plate_minutes=60, filament_g=100, price_per_kg=100), rates)
    assert r["plates"] == 2
    assert r["filament_g"] == 110  # scales with pieces
    assert r["hands_on_minutes"] == 20  # two plates to start and clear


def test_calculator_api_and_simple_mode(client):
    rates = client.get("/api/business/price/rates").json()
    assert rates["vat_pct"] == 25 and "materials" in rates
    r = client.put("/api/business/price/rates", json={"hourly_rate": 200, "kwh_price": 3}).json()
    assert r["hourly_rate"] == 200 and r["kwh_price"] == 3
    # the electricity price is shared with the filament module
    assert client.get("/api/filament/settings").json()["kwh_price"] == 3
    body = {"qty": 2, "plate_minutes": 120, "filament_g": 40, "markup_pct": 25}
    full = client.post("/api/business/price", json=body).json()
    simple = client.post("/api/business/price", json={**body, "simple": True}).json()
    assert simple["vat"] == 0
    assert not any(b["key"] == "labour" and b["amount"] for b in simple["breakdown"])
    assert simple["total"] < full["total"]


def test_source_from_product(client):
    p = client.post("/api/business/products", json={"name": "Krog", "units_per_plate": 8, "plate_minutes": 90,
                                                     "filament_g": 120, "price": 30}).json()
    s = client.get(f"/api/business/price/source?product_id={p['id']}").json()
    assert s["units_per_plate"] == 8 and s["plate_minutes"] == 90 and s["name"] == "Krog"
    assert client.get("/api/business/price/source").status_code == 400


# ---- quotes ------------------------------------------------------------
def test_quote_numbers_totals_and_valid_until(client):
    client.put("/api/business/sales/settings", json={"quote_prefix": "T-", "next_quote_number": 7, "quote_valid_days": 14})
    q = quote(client)
    assert q["number"] == "T-7" and q["status"] == "draft" and q["editable"]
    assert q["subtotal"] == 2440 and q["vat"] == 610 and q["total"] == 3050
    assert q["due_date"] > q["issue_date"]
    assert quote(client)["number"] == "T-8"
    q = client.put(f"/api/business/docs/{q['id']}", json={"discount_pct": 10}).json()
    assert q["net"] == 2196 and q["total"] == 2745


def test_accept_makes_order_and_invoice(client):
    q = quote(client)
    prod = client.get(f"/api/business/docs/{q['id']}/producible").json()
    assert prod["lines"] == ["Nøglering med logo"] and prod["skipped"] == ["Design"]
    client.post(f"/api/business/docs/{q['id']}/send")
    r = client.post(f"/api/business/docs/{q['id']}/decide", json={"accepted": True, "make_order": True, "make_invoice": True})
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["status"] == "accepted" and q["links"]["order"]
    order = client.get(f"/api/business/orders/{q['links']['order']['id']}").json()
    assert order["lines"][0]["qty"] == 100 and order["lines"][0]["unit_price"] == 18.4
    product = client.get(f"/api/business/products/{order['lines'][0]['product_id']}").json()
    assert product["units_per_plate"] == 10 and product["plate_minutes"] == 180
    inv = [m for m in q["made"] if m["kind"] == "invoice"][0]
    inv = client.get(f"/api/business/docs/{inv['id']}").json()
    assert inv["status"] == "draft" and inv["number"] == "" and inv["total"] == 3050
    assert not client.put(f"/api/business/docs/{q['id']}", json={"title": "x"}).json()["title"]  # decided: locked


def test_decline_and_undo(client):
    q = quote(client)
    assert client.post(f"/api/business/docs/{q['id']}/decide", json={"accepted": False}).json()["status"] == "declined"
    assert client.post(f"/api/business/docs/{q['id']}/undo").json()["status"] == "draft"


# ---- invoices ----------------------------------------------------------
def test_invoice_issue_lock_pay_and_credit(client):
    client.put("/api/business/sales/settings", json={"next_invoice_number": 41, "payment_days": 8})
    inv = client.post("/api/business/docs", json={"kind": "invoice", "customer": "Ole", "lines": lines()}).json()
    assert inv["number"] == ""
    d = client.post(f"/api/business/docs/{inv['id']}/issue").json()
    assert d["number"] == "41" and d["status"] == "sent" and not d["editable"] and d["due_date"]
    # locked: lines and customer can't change, but the internal note can
    d = client.put(f"/api/business/docs/{inv['id']}", json={"customer": "Someone else", "lines": [], "internal_note": "ring"}).json()
    assert d["customer"] == "Ole" and len(d["lines"]) == 2 and d["internal_note"] == "ring"
    assert client.delete(f"/api/business/docs/{inv['id']}").status_code == 409
    assert client.post(f"/api/business/docs/{inv['id']}/paid", json={"paid": True}).json()["status"] == "paid"
    cr = client.post(f"/api/business/docs/{inv['id']}/credit").json()
    assert cr["kind"] == "credit" and cr["number"] == "42" and cr["links"]["invoice"]["number"] == "41"
    assert client.get(f"/api/business/docs/{inv['id']}").json()["status"] == "credited"
    # the next invoice follows the series without gaps
    inv2 = client.post("/api/business/docs", json={"kind": "invoice", "customer": "Ole", "lines": lines()}).json()
    assert client.post(f"/api/business/docs/{inv2['id']}/issue").json()["number"] == "43"


def test_draft_invoice_can_be_deleted_and_needs_customer(client):
    inv = client.post("/api/business/docs", json={"kind": "invoice", "lines": lines()}).json()
    assert client.post(f"/api/business/docs/{inv['id']}/issue").status_code == 400
    assert client.delete(f"/api/business/docs/{inv['id']}").status_code == 204


def test_invoice_from_order_uses_shop_prices_incl_vat(client):
    p = client.post("/api/business/products", json={"name": "Krog", "price": 25}).json()
    o = client.post("/api/business/orders", json={"customer": "Ole", "lines": [{"product_id": p["id"], "qty": 4}]}).json()
    inv = client.post(f"/api/business/orders/{o['id']}/invoice").json()
    assert inv["private"] and inv["total"] == pytest.approx(100)
    # asking again opens the same invoice
    assert client.post(f"/api/business/orders/{o['id']}/invoice").json()["id"] == inv["id"]


def test_overview_and_customers(client):
    q = quote(client)
    client.post(f"/api/business/docs/{q['id']}/send")
    ov = client.get("/api/business/sales/overview").json()
    assert ov["quotes_waiting"] == 1 and ov["quotes_value"] == 2440
    assert client.get("/api/business/sales/customers?q=firma").json()[0]["company"] == "Firma A/S"


# ---- PDF ---------------------------------------------------------------
def _text(raw: bytes) -> bytes:
    out = b""
    i = 0
    while (i := raw.find(b"stream\n", i)) != -1:
        end = raw.find(b"\nendstream", i)
        try:
            out += zlib.decompress(raw[i + 7:end])
        except zlib.error:
            pass
        i = end + 10
    return out


def test_pdf_in_danish_with_logo(client):
    rows = [bytes([81, 70, 229, 255 if 10 <= y < 30 and 10 <= x < 110 else 0][i] for x in range(120) for i in range(4))
            for y in range(40)]
    png = make_png(120, 40, rows)
    assert client.post("/api/business/sales/logo", files={"file": ("l.png", png, "image/png")}).json()["has_logo"]
    client.put("/api/business/sales/settings", json={"vat_number": "12345678", "bank_reg": "1234", "bank_account": "567"})
    q = quote(client, lang="da")
    r = client.get(f"/api/business/docs/{q['id']}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-1.4") and r.content.rstrip().endswith(b"%%EOF")
    assert "Tilbud" in unquote(r.headers["content-disposition"])
    text = _text(r.content)
    assert b"TILBUD" in text and "Nøglering".encode("cp1252") in text and b"2.440,00 kr" in text
    assert b"/SMask" in r.content  # transparent logo kept
    inv = client.post("/api/business/docs", json={"kind": "invoice", "customer": "Ole", "lang": "en", "lines": lines()}).json()
    client.post(f"/api/business/docs/{inv['id']}/issue")
    text = _text(client.get(f"/api/business/docs/{inv['id']}/pdf").content)
    assert b"INVOICE" in text and b"reg. no. 1234" in text and b"3,050.00 kr" in text


def test_pdf_many_lines_makes_more_pages(client):
    many = [{"description": f"Linje {i} " + "lang tekst " * 12, "qty": 1, "unit_price": 10} for i in range(60)]
    q = client.post("/api/business/docs", json={"kind": "quote", "customer": "Ole", "lines": many}).json()
    raw = client.get(f"/api/business/docs/{q['id']}/pdf").content
    assert raw.count(b"/Type /Page ") >= 3


def test_png_decoder_all_filters_and_palette():
    w, h = 37, 23
    rgb = [bytes(v for x in range(w) for v in (x * 7 % 256, y * 11 % 256, (x * y) % 256)) for y in range(h)]
    img = pdf.load_image(make_png(w, h, rgb, ctype=2))
    assert (img.width, img.height, img.alpha) == (w, h, None)
    assert zlib.decompress(img.data) == b"".join(rgb)
    rgba = [bytes(v for x in range(w) for v in (x, y, 9, (x * 13 + y) % 256)) for y in range(h)]
    img = pdf.load_image(make_png(w, h, rgba, ctype=6))
    assert zlib.decompress(img.data) == b"".join(bytes(v for x in range(w) for v in (x, y, 9)) for y in range(h))
    assert zlib.decompress(img.alpha) == bytes((x * 13 + y) % 256 for y in range(h) for x in range(w))
    pal = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])
    idx = [bytes((x + y) % 3 for x in range(w)) for y in range(h)]
    img = pdf.load_image(make_png(w, h, idx, ctype=3, palette=pal))
    assert zlib.decompress(img.data) == b"".join(bytes(v for i in r for v in pal[i * 3:i * 3 + 3]) for r in idx)
    with pytest.raises(pdf.ImageError):
        pdf.load_image(b"GIF89a")


def test_wrap_and_money_format():
    rows = pdf.wrap("a " * 200, 100, 10)
    assert len(rows) > 3 and all(pdf.text_width(r, 10) <= 100 for r in rows)
    assert fmt_money(1234.5, "da", "kr") == "1.234,50 kr"
    assert fmt_money(-1234.5, "en", "kr") == "-1,234.50 kr"


# ---- hobby -> business ---------------------------------------------------
def test_hobby_price_survives_upgrade_to_business(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post("/api/setup", json={"profile": "hobby", "farm_name": "", "printer_count": 1, "done": True,
                                   "modules": {"business": False}})
        assert not c.get("/api/settings").json()["modules.business"]
        c.post("/api/filament/spools", json={"material": "PLA", "net_weight_g": 1000, "price": 150})
        # the hobby page saves a price as a draft quote without VAT
        price = c.post("/api/business/price", json={"simple": True, "plate_minutes": 90, "filament_g": 40, "markup_pct": 25}).json()
        d = c.post("/api/business/docs", json={"kind": "quote", "title": "Drage", "customer": "Mikkel", "private": True,
                                               "vat_pct": 0, "lines": [{"description": "Drage", "qty": 1,
                                                                        "unit_price": price["unit_price"]}]}).json()
        # upgrade: the settings page switches the profile and turns the business features on
        c.put("/api/settings", json={"profile": "business", "modules.business": True})
        s = c.get("/api/settings").json()
        assert s["profile"] == "business" and s["modules.business"]
        kept = c.get("/api/business/docs?kind=quote").json()
        assert [x["id"] for x in kept] == [d["id"]] and kept[0]["total"] == price["unit_price"]
        assert len(c.get("/api/filament/spools").json()) == 1
