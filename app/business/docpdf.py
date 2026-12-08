"""Lays out a quote, invoice or credit note as an A4 PDF (see pdf.py for the drawing)."""
from __future__ import annotations

import datetime as dt

from ..currency import fmt as fmt_cur
from ..i18n import tr
from .pdf import Pdf, hex_rgb, text_width, wrap

W, H = 595.28, 841.89
L, R = 50.0, W - 50.0
BOTTOM = H - 92  # content stops here; the footer goes below
INK = (0.11, 0.12, 0.15)
INK2 = (0.38, 0.40, 0.46)
LINE = (0.86, 0.87, 0.90)
MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "da": "jan. feb. mar. apr. maj jun. jul. aug. sep. okt. nov. dec.".split(),
}


def fmt_money(v: float, lang: str, currency: str = "", decimals: int = 2) -> str:
    s = f"{abs(v):,.{decimals}f}"
    if lang == "da":
        s = s.replace(",", "§").replace(".", ",").replace("§", ".")
    s = ("-" if v < 0 else "") + s
    return fmt_cur(s, currency)


def fmt_qty(v: float, lang: str) -> str:
    if abs(v - round(v)) < 1e-9:
        return fmt_money(round(v), lang, decimals=0)
    s = f"{v:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "§").replace(".", ",").replace("§", ".") if lang == "da" else s


def fmt_date(s: str | None, lang: str) -> str:
    if not s:
        return ""
    try:
        d = dt.date.fromisoformat(s[:10])
    except ValueError:
        return s
    m = MONTHS.get(lang, MONTHS["en"])[d.month - 1]
    return f"{d.day}. {m} {d.year}" if lang == "da" else f"{d.day} {m} {d.year}"


def _mix(c, w: float):
    """Colour ``c`` mixed with white: w = 0 keeps it, 1 is white."""
    return tuple(x + (1 - x) * w for x in c)


def render(d: dict, s: dict, logo=None) -> bytes:
    lang = d.get("lang") or "en"
    T = lambda text, **kw: tr(text, lang=lang, **kw)  # noqa: E731
    cur = s.get("currency") or ""
    try:  # the built-in PDF fonts only have WinAnsi letters (kr, €, £, $, ¥ are fine; ₹, zł are not): use the code then
        cur.encode("cp1252")
    except UnicodeEncodeError:
        cur = s.get("currency_code") or cur
    money = lambda v: fmt_money(v, lang, cur)  # noqa: E731
    accent = hex_rgb(s.get("color"))
    soft = _mix(accent, 0.9)
    snd = s.get("sender") or {}
    kind = d["kind"]
    sign = -1 if kind == "credit" else 1
    vat_f = 1 + (d["vat_pct"] or 0) / 100
    incl = bool(d["private"])
    title = {"quote": T("Quote"), "invoice": T("Invoice"), "credit": T("Credit note")}[kind]

    doc = Pdf(title=f"{title} {d['number']}".strip(), author=snd.get("name") or "")
    pages = []

    def footer_text() -> str:
        bits = [snd.get("name"), ", ".join(x for x in (snd.get("address"), f"{snd.get('zip') or ''} {snd.get('city') or ''}".strip()) if x),
                f"{T('VAT no.')} {s['vat_number']}" if s.get("vat_number") else "", snd.get("email"), snd.get("phone"),
                s.get("website")]
        return "  ·  ".join(b for b in bits if b)

    def new_page(first: bool):
        p = doc.add_page()
        pages.append(p)
        p.rect(0, 0, W, 6, fill=accent)
        return p

    p = new_page(True)

    # ---- header: logo / name left, title + facts right
    y = 46.0
    logo_bottom = y
    if logo is not None:
        max_w, max_h = 170.0, 64.0
        k = min(max_w / logo.width, max_h / logo.height)
        lw, lh = logo.width * k, logo.height * k
        p.image(logo, L, y, lw, lh)
        logo_bottom = y + lh
    elif snd.get("name"):
        rows = wrap(snd["name"], 260, 18, True)[:2]
        p.lines(L, y + 18, rows, 18, True, accent, 22)
        logo_bottom = y + 22 * len(rows)
    p.text(R, y + 22, title.upper(), 22, True, accent, "right")
    facts = []
    if d["number"]:
        facts.append((T("Number"), d["number"]))
    elif kind == "invoice":
        facts.append((T("Number"), T("Draft - not issued yet")))
    if d["issue_date"]:
        facts.append((T("Date"), fmt_date(d["issue_date"], lang)))
    if kind == "quote" and d["due_date"]:
        facts.append((T("Valid until"), fmt_date(d["due_date"], lang)))
    if kind == "invoice" and d["due_date"]:
        facts.append((T("Due date"), fmt_date(d["due_date"], lang)))
    if kind == "credit" and d["links"].get("invoice"):
        facts.append((T("Credits invoice"), d["links"]["invoice"]["number"]))
    if d["reference"]:
        facts.append((T("Your reference"), d["reference"]))
    fy = y + 42
    for k_, v in facts:
        p.text(R - 120, fy, k_, 9, False, INK2, "right")
        for i, row in enumerate(wrap(v, 112, 9.5, True)[:2]):
            p.text(R, fy + i * 12, row, 9.5, True, INK, "right")
            if i:
                fy += 12
        fy += 14
    if kind == "invoice" and d["status"] == "paid":
        badge = T("Paid")
        bw = text_width(badge.upper(), 10, True) + 22
        p.rect(R - bw, fy - 2, bw, 20, fill=(0.88, 0.97, 0.91), stroke=(0.15, 0.6, 0.35), radius=10)
        p.text(R - bw / 2, fy + 12, badge.upper(), 10, True, (0.12, 0.5, 0.28), "center")
        fy += 26

    # ---- customer and sender
    y = max(logo_bottom + 34, fy + 14, 150)
    col_w = (R - L) / 2 - 20
    cust = [d["company"], d["customer"] if d["customer"] != d["company"] else "", d["address"],
            f"{d['zip']} {d['city']}".strip(), d["country"]]
    cust = [c for c in cust if c]
    if d["vat_number"]:
        cust.append(f"{T('VAT no.')} {d['vat_number']}")
    cust += [c for c in (d["email"], d["phone"]) if c]
    p.text(L, y, (T("To") if kind == "quote" else T("Bill to")).upper(), 8, True, INK2)
    yy = y + 16
    for i, row in enumerate(cust):
        for part in wrap(row, col_w, 10, i == 0):
            p.text(L, yy, part, 10, i == 0, INK)
            yy += 13.5
    sender = [snd.get("name"), snd.get("address"), f"{snd.get('zip') or ''} {snd.get('city') or ''}".strip(),
              f"{T('VAT no.')} {s['vat_number']}" if s.get("vat_number") else "", snd.get("email"), snd.get("phone")]
    sender = [x for x in sender if x]
    sx = L + (R - L) / 2 + 20
    if sender:
        p.text(sx, y, T("From").upper(), 8, True, INK2)
        ys = y + 16
        for i, row in enumerate(sender):
            for part in wrap(row, col_w, 10, i == 0):
                p.text(sx, ys, part, 10, i == 0, INK)
                ys += 13.5
        yy = max(yy, ys)
    y = yy + 22

    # ---- title and intro
    if d["title"]:
        for row in wrap(d["title"], R - L, 14, True):
            p.text(L, y, row, 14, True, INK)
            y += 18
        y += 2
    if d["intro"]:
        for row in wrap(d["intro"], R - L, 10):
            p.text(L, y, row, 10, False, INK)
            y += 14
        y += 6
    y += 6

    # ---- lines
    c_qty, c_unit, c_amt = R - 205, R - 95, R - 8
    desc_w = c_qty - 60 - (L + 8)

    def table_head(p, y):
        p.rect(L, y, R - L, 24, fill=soft, radius=6)
        p.text(L + 8, y + 15.5, T("Description"), 8.5, True, INK2)
        p.text(c_qty, y + 15.5, T("Quantity"), 8.5, True, INK2, "right")
        p.text(c_unit, y + 15.5, T("Unit price") + (f" ({T('incl. VAT')})" if incl else ""), 8.5, True, INK2, "right")
        p.text(c_amt, y + 15.5, T("Amount"), 8.5, True, INK2, "right")
        return y + 24 + 16

    y = table_head(p, y)
    unit_name = {"pcs": T("pcs"), "hours": T("hours"), "none": ""}
    for ln in d["lines"]:
        rows = wrap(ln["description"], desc_w, 10)
        need = 14 * len(rows) + 12
        if y + need > BOTTOM:
            p = new_page(False)
            y = table_head(p, 46)
        price = ln["unit_price"] * (vat_f if incl else 1)
        amount = ln["qty"] * price
        p.lines(L + 8, y, rows, 10, False, INK, 14)
        q = fmt_qty(ln["qty"], lang)
        u = unit_name.get(ln["unit"], "")
        p.text(c_qty, y, f"{q} {u}".strip(), 10, False, INK, "right")
        p.text(c_unit, y, money(price), 10, False, INK, "right")
        p.text(c_amt, y, money(sign * amount), 10, True, INK, "right")
        y += 14 * (len(rows) - 1) + 10
        p.line(L, y, R, y, LINE)
        y += 16

    # ---- totals
    tot = []
    if incl:
        sub = d["subtotal"] * vat_f
        if d["discount"]:
            tot.append((T("Subtotal"), sub))
            tot.append((T("Discount {p} %", p=fmt_qty(d["discount_pct"], lang)), -d["discount"] * vat_f))
        total_label = T("Total")
        after = [(T("Of which VAT {p} %", p=fmt_qty(d["vat_pct"], lang)), d["vat"])]
    else:
        tot.append((T("Subtotal"), d["subtotal"]))
        if d["discount"]:
            tot.append((T("Discount {p} %", p=fmt_qty(d["discount_pct"], lang)), -d["discount"]))
            tot.append((T("Total excl. VAT"), d["net"]))
        tot.append((T("VAT {p} %", p=fmt_qty(d["vat_pct"], lang)), d["vat"]))
        total_label = T("Total incl. VAT")
        after = []
    need = 18 * len(tot) + 40 + 16 * len(after)
    if y + need > BOTTOM:
        p = new_page(False)
        y = 60
    tx = R - 250
    y += 2
    for label, v in tot:
        p.text(tx, y, label, 10, False, INK2)
        p.text(c_amt, y, money(sign * v), 10, False, INK, "right")
        y += 18
    y += 2
    p.rect(tx - 10, y - 4, R - tx + 10, 30, fill=accent, radius=8)
    p.text(tx, y + 15, f"{total_label}", 11.5, True, (1, 1, 1))
    p.text(c_amt, y + 15, money(sign * d["total"]), 12.5, True, (1, 1, 1), "right")
    y += 30 + 14
    for label, v in after:
        p.text(tx, y, label, 9, False, INK2)
        p.text(c_amt, y, money(sign * v), 9, False, INK2, "right")
        y += 15
    y += 14

    # ---- payment details (invoices)
    def block(heading: str, rows: list[str], bold_first=False):
        nonlocal p, y
        rows = [r for row in rows for r in wrap(row, R - L, 9.5)]
        if not rows:
            return
        if y + 20 + 13.5 * len(rows) > BOTTOM:
            p = new_page(False)
            y = 60
        p.text(L, y, heading.upper(), 8, True, INK2)
        y += 15
        for i, r in enumerate(rows):
            p.text(L, y, r, 9.5, bold_first and i == 0, INK)
            y += 13.5
        y += 12

    if kind == "invoice" and d["status"] != "paid":
        pay = []
        if d["due_date"]:
            pay.append(T("Please pay {amount} no later than {date}.", amount=money(d["total"]), date=fmt_date(d["due_date"], lang)))
        if s.get("bank_reg") or s.get("bank_account"):
            pay.append(T("Bank: reg. no. {reg}, account no. {acc}", reg=s.get("bank_reg") or "-", acc=s.get("bank_account") or "-"))
        if s.get("iban"):
            pay.append(f"IBAN: {s['iban']}" + (f"   SWIFT/BIC: {s['swift']}" if s.get("swift") else ""))
        if s.get("mobilepay"):
            pay.append(f"MobilePay: {s['mobilepay']}")
        if d["number"]:
            pay.append(T("Please mark the payment with invoice number {n}.", n=d["number"]))
        block(T("Payment"), pay)
    if d["note"]:
        block(T("Notes") if kind != "quote" else T("Terms"), [d["note"]])

    # ---- footer on every page
    foot = footer_text()
    n = len(pages)
    for i, pg in enumerate(pages, 1):
        pg.line(L, H - 52, R, H - 52, LINE)
        rows = wrap(foot, R - L - 60, 8)
        pg.lines(L, H - 38, rows[:2], 8, False, INK2, 11)
        if n > 1:
            pg.text(R, H - 38, f"{i}/{n}", 8, False, INK2, "right")
    if s.get("footer"):
        # the owner's own footer text goes right above the line on the last page
        last = pages[-1]
        rows = wrap(s["footer"], R - L, 8.5)[:2]
        fy = H - 60 - 12 * (len(rows) - 1)
        last.lines(L, fy, rows, 8.5, False, INK2, 12)
    return doc.output()
