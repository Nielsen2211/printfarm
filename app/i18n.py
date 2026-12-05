"""Server-side translations.

English is the source language. Write every text a user can see (HTTPException
details, notification texts, names shown in the UI) in English and wrap it in
``tr()``; put the Danish version in a ``DA`` dict that the feature registers with
``add_translations("da", DA)``. See ARCHITECTURE.md, "Language".

    raise HTTPException(404, tr("Printer not found"))
    tr("{name} is ready again", name=p.name)

Which language: inside an API request the browser's choice (the ``X-Lang``
header that ``api()`` in ui.js sends); elsewhere (notifications, background
jobs) the app-wide setting ``language``, which ``set_default_language`` keeps in
step. A missing translation falls back to English.
"""
from __future__ import annotations

from contextvars import ContextVar

LANGUAGES = {"en": "English", "da": "Dansk"}
DEFAULT_LANG = "en"

_DICTS: dict[str, dict[str, str]] = {"en": {}, "da": {}}
_request_lang: ContextVar[str | None] = ContextVar("printfarm_lang", default=None)
_default = DEFAULT_LANG


def add_translations(lang: str, entries: dict[str, str]) -> None:
    """Register translations: ``add_translations("da", {"Printer not found": "Printeren findes ikke"})``."""
    _DICTS.setdefault(lang, {}).update(entries)


def set_default_language(lang: str | None) -> None:
    """App-wide language for texts made outside a request (notifications)."""
    global _default
    _default = lang if lang in LANGUAGES else DEFAULT_LANG


def default_language() -> str:
    return _default


def current_language() -> str:
    return _request_lang.get() or _default


def use_language(lang: str | None):
    """Set the language for the current request/task. Returns a token for ``reset_language``."""
    return _request_lang.set(lang if lang in LANGUAGES else None)


def reset_language(token) -> None:
    _request_lang.reset(token)


def tr(text: str, lang: str | None = None, **vars) -> str:
    """Translate ``text`` (English) to the current language and fill ``{placeholders}``."""
    lang = lang or current_language()
    out = _DICTS.get(lang, {}).get(text, text) if lang != "en" else text
    if vars:
        try:
            out = out.format(**vars)
        except (KeyError, IndexError, ValueError):
            out = text.format(**vars)
    return out


def translations(lang: str) -> dict[str, str]:
    return dict(_DICTS.get(lang, {}))


def _load_core() -> None:
    from .da import DA
    add_translations("da", DA)


_load_core()
