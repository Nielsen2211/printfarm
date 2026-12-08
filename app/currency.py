"""The one currency Spoolmill shows every price in: spools, cost per print, statistics, the price calculator,
orders, quotes and invoices.

Stored as an ISO code in the setting ``currency`` (picked in the setup guide and under Settings). Everything that
used to have its own free-text currency (Filament settings, Business settings, both "kr" by default) now reads
and writes this one, as the short symbol people expect to see after or before an amount ("kr", "€", "$").
Installs from before keep what they had: "kr" becomes DKK, "€" EUR, and so on (``from_text``).
"""
from __future__ import annotations

import json

# code -> (symbol, symbol goes before the amount). Kept short on purpose: the currencies of the countries the
# app is used in, plus the big ones. Anything else can still be typed as a code (shown as the code).
CURRENCIES: dict[str, tuple[str, bool]] = {
    "DKK": ("kr", False), "SEK": ("kr", False), "NOK": ("kr", False), "ISK": ("kr", False),
    "EUR": ("€", False), "GBP": ("£", True), "USD": ("$", True), "CAD": ("CA$", True), "AUD": ("A$", True),
    "NZD": ("NZ$", True), "CHF": ("CHF", False), "PLN": ("zł", False), "CZK": ("Kč", False), "HUF": ("Ft", False),
    "RON": ("lei", False), "BGN": ("лв", False), "TRY": ("₺", True), "UAH": ("₴", False), "JPY": ("¥", True),
    "CNY": ("¥", True), "KRW": ("₩", True), "INR": ("₹", True), "BRL": ("R$", True), "MXN": ("MX$", True),
    "ZAR": ("R", True), "SGD": ("S$", True), "HKD": ("HK$", True), "ILS": ("₪", True),
}
DEFAULT = "DKK"  # what every install showed before the setting existed ("kr")

# old free-text values -> code
_TEXT = {"kr": "DKK", "kr.": "DKK", "dkr": "DKK", ",-": "DKK", "€": "EUR", "eur": "EUR", "euro": "EUR", "$": "USD",
         "usd": "USD", "£": "GBP", "gbp": "GBP", "sek": "SEK", "nok": "NOK", "chf": "CHF", "zł": "PLN", "zl": "PLN"}


def from_text(text: str | None) -> str:
    t = (text or "").strip()
    if not t:
        return DEFAULT
    if t.upper() in CURRENCIES:
        return t.upper()
    return _TEXT.get(t.lower(), t.upper()[:8])


def _raw(db, key: str):
    r = db.one("SELECT value FROM settings WHERE key = ?", (key,))
    return json.loads(r["value"]) if r else None


def code(db) -> str:
    """The owner's currency. Before it was picked: the old Filament or Business currency, else DKK."""
    c = _raw(db, "currency")
    if c:
        return str(c)
    old = _raw(db, "filament.currency") or (_raw(db, "business") or {}).get("currency")
    return from_text(old)


def symbol_of(c: str) -> str:
    return CURRENCIES.get(c, (c, False))[0]


def symbol(db) -> str:
    return symbol_of(code(db))


def set_code(db, value: str) -> str:
    c = from_text(value)
    db.execute("INSERT INTO settings (key, value) VALUES ('currency', ?) "
               "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (json.dumps(c),))
    return c


def fmt(number: str, sym: str) -> str:
    """Put the symbol on the right side of an already formatted number ("12,50 kr", "$12.50")."""
    before = any(sym == s and pre for s, pre in CURRENCIES.values())
    if not sym:
        return number
    if before:
        return f"-{sym}{number[1:]}" if number.startswith("-") else f"{sym}{number}"
    return f"{number} {sym}"
