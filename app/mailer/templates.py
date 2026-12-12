"""Plain, professional e-mails: the company logo and name at the top, short messages, one link.

Table layout and inline styles, so it looks the same in Outlook, Gmail and on a phone. Every mail also has a
plain-text part with the same words. Dark mode: mail apps that follow it (Apple Mail, Outlook, Thunderbird) get dark
colours from the small <style> block (classes ``sm-*``); the inline colours are the light look for the rest.
"""
from __future__ import annotations

import html as _html
import re
from datetime import datetime

from ..i18n import current_language, tr

FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
INK, MUTED, LINE, BG = "#1f2328", "#59636e", "#d8dee4", "#f6f8fa"
# dark: page, card, ink, muted, line
D_BG, D_CARD, D_INK, D_MUTED, D_LINE = "#0d1117", "#161b22", "#e6edf3", "#9198a1", "#30363d"
DARK_CSS = (
    ":root{color-scheme:light dark;supported-color-schemes:light dark}"
    "@media (prefers-color-scheme:dark){"
    f".sm-bg{{background:{D_BG}!important}}.sm-card{{background:{D_CARD}!important;border-color:{D_LINE}!important}}"
    f".sm-ink{{color:{D_INK}!important}}.sm-muted{{color:{D_MUTED}!important}}.sm-line{{border-color:{D_LINE}!important}}}}"
    # Outlook.com / Outlook apps mark dark mode with data-ogsc / data-ogsb instead of the media query
    f"[data-ogsb] .sm-bg{{background:{D_BG}!important}}[data-ogsb] .sm-card{{background:{D_CARD}!important}}"
    f"[data-ogsc] .sm-ink{{color:{D_INK}!important}}[data-ogsc] .sm-muted{{color:{D_MUTED}!important}}"
)


def _e(s) -> str:
    return _html.escape(str(s or ""))


def _accent(c: str | None) -> str:
    return c if c and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else "#2563eb"


def fmt_time(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return d.strftime("%d.%m %H:%M") if current_language() == "da" else d.strftime("%b %d, %H:%M").replace(" 0", " ")


def fmt_dur(s: float) -> str:
    s = int(s or 0)
    h, m = s // 3600, (s % 3600) // 60
    return tr("{h}h {m}m", h=h, m=m) if h else f"{max(m, 1)}m"


def fmt_date(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return d.strftime("%d.%m.%Y") if current_language() == "da" else f"{d:%B} {d.day}, {d.year}"


def render(brand: dict, heading: str, sections: list[tuple[str, list[dict]]], *, intro: str = "",
           button: tuple[str, str] | None = None, footer: str = "", footer_link: tuple[str, str] | None = None,
           show_times: bool = False) -> tuple[str, str]:
    """-> (text, html). sections: [(title or "", [{title, body, at, url, facts}])], facts: [(label, value)].
    An item with no title shows only its words (a mail about one message: the heading already says it)."""
    name = brand.get("name") or "Spoolmill"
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
            if head.strip():
                t.append(head)
            if it.get("body"):
                t.append(it["body"])
            for k, v in it.get("facts") or []:
                t.append(f"{k}: {v}")
            if it.get("url"):
                t.append(it["url"])
            t.append("")
    if button:
        t += [f"{button[0]}: {button[1]}", ""]
    if footer:
        t += ["--", footer]
        if footer_link:
            t.append(f"{footer_link[0]}: {footer_link[1]}")
    text = "\n".join(t).strip() + "\n"

    # ---- HTML
    logo = (f'<img src="cid:logo" alt="{_e(name)}" height="36" style="display:block;height:36px;max-width:200px;border:0">'
            if brand.get("logo") else "")
    top = (f'<td style="padding:20px 28px;border-bottom:3px solid {accent}">'
           f'<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
           # like the request page: the logo alone when there is one (it usually holds the name already)
           + (f'<td style="vertical-align:middle">{logo}</td>' if logo
              else f'<td class="sm-ink" style="vertical-align:middle;font:600 16px {FONT};color:{INK}">{_e(name)}</td>')
           + '</tr></table></td>')
    rows = [f'<h1 class="sm-ink" style="margin:0 0 12px;font:600 20px/1.3 {FONT};color:{INK}">{_e(heading)}</h1>']
    if intro:
        rows.append(f'<p class="sm-ink" style="margin:0 0 16px;font:15px/1.5 {FONT};color:{INK}">{_e(intro)}</p>')
    for st, items in sections:
        if st:
            rows.append(f'<h2 class="sm-muted" style="margin:20px 0 6px;font:600 12px {FONT};letter-spacing:.04em;text-transform:uppercase;'
                        f'color:{MUTED}">{_e(st)}</h2>')
        for it in items:
            when = (f'<span class="sm-muted" style="color:{MUTED};font-weight:400">{_e(fmt_time(it["at"]))} &middot; </span>'
                    if show_times and it.get("at") else "")
            title = _e(it.get("title"))
            if it.get("url"):
                title = f'<a class="sm-ink" href="{_e(it["url"])}" style="color:{INK};text-decoration:none">{title}</a>'
            alone = not it.get("title") and not when  # the only message: no line above, a bit larger
            facts = ""
            if it.get("facts") and alone:  # a small table that reads at a glance
                facts = "".join(
                    f'<tr><td class="sm-muted sm-line" width="1%" style="padding:7px 20px 7px 0;border-top:1px solid {LINE};'
                    f'font:13px/1.4 {FONT};color:{MUTED};white-space:nowrap;vertical-align:top">{_e(k)}</td>'
                    f'<td class="sm-ink sm-line" style="padding:7px 0;border-top:1px solid {LINE};font:600 14px/1.4 {FONT};'
                    f'color:{INK}">{_e(v)}</td></tr>' for k, v in it["facts"])
                facts = (f'<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
                         f'style="margin-top:14px;border-bottom:1px solid {LINE}" class="sm-line">{facts}</table>')
            elif it.get("facts"):  # in a mail with several messages: one quiet line
                facts = (f'<div class="sm-muted" style="margin-top:3px;font:13px/1.5 {FONT};color:{MUTED}">'
                         + " &middot; ".join(f'{_e(k)}: <b class="sm-ink" style="color:{INK};font-weight:600">{_e(v)}</b>'
                                             for k, v in it["facts"]) + "</div>")
            rows.append((f'<div style="padding:0">' if alone else
                         f'<div class="sm-line" style="padding:10px 0;border-top:1px solid {LINE}">')
                        + (f'<div class="sm-ink" style="font:600 15px/1.4 {FONT};color:{INK}">{when}{title}</div>'
                           if title or when else "")
                        + (f'<div class="sm-ink" style="margin-top:2px;font:{15 if alone else 14}px/1.5 {FONT};color:{INK}">'
                           f'{_e(it["body"])}</div>' if it.get("body") else "")
                        + facts + "</div>")
    if button:
        rows.append(f'<p style="margin:22px 0 4px"><a href="{_e(button[1])}" style="display:inline-block;padding:10px 18px;'
                    f'background:{accent};color:#ffffff;border-radius:6px;font:600 14px {FONT};text-decoration:none">'
                    f'{_e(button[0])}</a></p>')
    body = "".join(rows)
    link = (f' <a class="sm-muted" href="{_e(footer_link[1])}" style="color:{MUTED};text-decoration:underline">'
            f'{_e(footer_link[0])}</a>' if footer_link else "")
    foot = (f'<tr><td class="sm-muted sm-line" style="padding:14px 28px;border-top:1px solid {LINE};font:12px/1.5 {FONT};'
            f'color:{MUTED}">{_e(footer)}{link}</td></tr>' if footer else "")
    lang = current_language()
    html = (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">'
            f'<title>{_e(heading)}</title><style>{DARK_CSS}</style></head>'
            f'<body class="sm-bg" style="margin:0;padding:0;background:{BG}">'
            f'<table class="sm-bg" role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG}"><tr>'
            f'<td align="center" style="padding:24px 12px">'
            f'<table class="sm-card" role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="max-width:600px;background:#ffffff;border:1px solid {LINE};border-radius:8px">'
            f'<tr>{top}</tr><tr><td style="padding:22px 28px 26px">{body}</td></tr>{foot}</table>'
            f'</td></tr></table></body></html>')
    return text, html
