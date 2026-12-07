"""Plain, professional e-mails: the company logo and name at the top, short messages, one link.

Table layout and inline styles only, so it looks the same in Outlook, Gmail and on a phone. Every mail also has a
plain-text part with the same words.
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime

from ..i18n import current_language

FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
INK, MUTED, LINE, BG = "#1f2328", "#59636e", "#d8dee4", "#f6f8fa"


def _e(s) -> str:
    return _html.escape(str(s or ""))


def _accent(c: str | None) -> str:
    return c if c and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#2563eb"


def fmt_time(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return d.strftime("%d.%m %H:%M") if current_language() == "da" else d.strftime("%b %d, %H:%M").replace(" 0", " ")


def fmt_date(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return d.strftime("%d.%m.%Y") if current_language() == "da" else f"{d:%B} {d.day}, {d.year}"


def render(brand: dict, heading: str, sections: list[tuple[str, list[dict]]], *, intro: str = "",
           button: tuple[str, str] | None = None, footer: str = "", show_times: bool = False) -> tuple[str, str]:
    """-> (text, html). sections: [(title or "", [{title, body, at, url}])]."""
    name = brand.get("name") or "PrintFarm"
    accent = _accent(brand.get("accent"))

    # ---- plain text
    t = [heading, ""]
    if intro:
        t += [intro, ""]
    for st, items in sections:
        if st:
            t += [st.upper(), ""]
        for it in items:
            head = (fmt_time(it["at"]) + "  " if show_times and it.get("at") else "") + (it.get("title") or "")
            t.append(head)
            if it.get("body"):
                t.append(it["body"])
            if it.get("url"):
                t.append(it["url"])
            t.append("")
    if button:
        t += [f"{button[0]}: {button[1]}", ""]
    if footer:
        t += ["--", footer]
    text = "\n".join(t).strip() + "\n"

    # ---- HTML
    logo = (f'<img src="cid:logo" alt="{_e(name)}" height="36" style="display:block;height:36px;max-width:200px;border:0">'
            if brand.get("logo") else "")
    top = (f'<td style="padding:20px 28px;border-bottom:3px solid {accent}">'
           f'<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
           # like the request page: the logo alone when there is one (it usually holds the name already)
           + (f'<td style="vertical-align:middle">{logo}</td>' if logo
              else f'<td style="vertical-align:middle;font:600 16px {FONT};color:{INK}">{_e(name)}</td>')
           + '</tr></table></td>')
    rows = [f'<h1 style="margin:0 0 12px;font:600 20px/1.3 {FONT};color:{INK}">{_e(heading)}</h1>']
    if intro:
        rows.append(f'<p style="margin:0 0 16px;font:15px/1.5 {FONT};color:{INK}">{_e(intro)}</p>')
    for st, items in sections:
        if st:
            rows.append(f'<h2 style="margin:20px 0 6px;font:600 12px {FONT};letter-spacing:.04em;text-transform:uppercase;'
                        f'color:{MUTED}">{_e(st)}</h2>')
        for it in items:
            when = (f'<span style="color:{MUTED};font-weight:400">{_e(fmt_time(it["at"]))} &middot; </span>'
                    if show_times and it.get("at") else "")
            title = _e(it.get("title"))
            if it.get("url"):
                title = f'<a href="{_e(it["url"])}" style="color:{INK};text-decoration:none">{title}</a>'
            rows.append(f'<div style="padding:10px 0;border-top:1px solid {LINE}">'
                        f'<div style="font:600 15px/1.4 {FONT};color:{INK}">{when}{title}</div>'
                        + (f'<div style="margin-top:2px;font:14px/1.5 {FONT};color:{INK}">{_e(it["body"])}</div>' if it.get("body") else "")
                        + "</div>")
    if button:
        rows.append(f'<p style="margin:22px 0 4px"><a href="{_e(button[1])}" style="display:inline-block;padding:10px 18px;'
                    f'background:{accent};color:#ffffff;border-radius:6px;font:600 14px {FONT};text-decoration:none">'
                    f'{_e(button[0])}</a></p>')
    body = "".join(rows)
    foot = (f'<tr><td style="padding:14px 28px;font:12px/1.5 {FONT};color:{MUTED}">{_e(footer)}</td></tr>' if footer else "")
    lang = current_language()
    html = (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{_e(heading)}</title></head>'
            f'<body style="margin:0;padding:0;background:{BG}">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr>'
            f'<td align="center" style="padding:24px 12px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;'
            f'border:1px solid {LINE};border-radius:8px">'
            f'<tr>{top}</tr><tr><td style="padding:22px 28px 26px">{body}</td></tr>{foot}</table>'
            f'</td></tr></table></body></html>')
    return text, html
