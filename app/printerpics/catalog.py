"""Which printer model is this, and where does its maker show a product photo?

Pure data + matching, no network. Each model lists *sources* tried in order by ``fetch.py``:

- ``("shop", base, handle)``: a Shopify store's ``/products/<handle>.js`` (product JSON with images and variants);
  for the combo variant the image of a variant whose title says Combo/AMS is used.
- ``("search", base, query)``: a Shopify store's ``/search/suggest.json`` (handles change, searches keep working).
- ``("page", url)``: any web page; its ``og:image`` / ``twitter:image`` is used.

The photos are never shipped with PrintFarm: each install downloads them from the maker for its own printers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BAMBU = "https://us.store.bambulab.com"
CREALITY = "https://store.creality.com"
ELEGOO = "https://us.elegoo.com"
ANYCUBIC = "https://store.anycubic.com"
PRUSA = ("prusalink", "octoprint", "moonraker")


@dataclass(frozen=True)
class Model:
    key: str
    brand: str
    name: str
    pattern: str  # regex on the normalized model text (see normalize)
    sources: tuple = ()
    combo: str = ""  # name of the combo variant ("P1S Combo"), empty when there is none
    combo_sources: tuple = ()  # tried first for the combo picture, then ``sources``
    kinds: tuple = field(default_factory=tuple)  # adapter kinds this model can be (empty: any)


def _bambu(key, name, pattern, handle, combo="", combo_handle=""):
    combo_src = ((("shop", BAMBU, combo_handle),) if combo_handle else ()) + ((("search", BAMBU, combo),) if combo else ())
    return Model(key, "Bambu Lab", name, pattern,
                 (("shop", BAMBU, handle), ("search", BAMBU, name)), combo, combo_src, ("bambu",))


MODELS: tuple[Model, ...] = (
    # Bambu Lab: the AMS turns a printer into the "Combo" (the printer reports its AMS, so this is automatic)
    _bambu("bambu-x1e", "X1E", r"\bx1 ?e\b", "x1e"),
    _bambu("bambu-x1c", "X1 Carbon", r"\bx1 ?c\b|\bx1 carbon\b|\bx1\b", "x1-carbon", "X1 Carbon Combo"),
    _bambu("bambu-p1p", "P1P", r"\bp1 ?p\b", "p1p"),
    _bambu("bambu-p1s", "P1S", r"\bp1 ?s\b", "p1s", "P1S Combo"),
    _bambu("bambu-p2s", "P2S", r"\bp2 ?s\b", "p2s", "P2S Combo"),
    _bambu("bambu-a1-mini", "A1 mini", r"\ba1 ?mini\b|\ba1m\b", "a1-mini", "A1 mini Combo"),
    _bambu("bambu-a1", "A1", r"\ba1\b", "a1", "A1 Combo"),
    _bambu("bambu-h2d", "H2D", r"\bh2 ?d\b", "h2d", "H2D Combo"),
    _bambu("bambu-h2s", "H2S", r"\bh2 ?s\b", "h2s", "H2S Combo"),
    _bambu("bambu-h2c", "H2C", r"\bh2 ?c\b", "h2c", "H2C Combo"),
    # Prusa (not a Shopify store: the product page's og:image)
    Model("prusa-core-one", "Prusa", "CORE One", r"\bcore ?one\b|\bcoreone\b",
          (("page", "https://www.prusa3d.com/product/prusa-core-one/"),), kinds=PRUSA),
    Model("prusa-mk4s", "Prusa", "MK4S", r"\bmk4 ?s\b",
          (("page", "https://www.prusa3d.com/product/original-prusa-mk4s/"),)),
    Model("prusa-mk4", "Prusa", "MK4", r"\bmk4\b",
          (("page", "https://www.prusa3d.com/product/original-prusa-mk4-3d-printer/"),)),
    Model("prusa-mk3", "Prusa", "MK3S+", r"\bmk3",
          (("page", "https://www.prusa3d.com/product/original-prusa-i3-mk3s-kit-3/"),)),
    Model("prusa-mini", "Prusa", "MINI+", r"\bmini\b",
          (("page", "https://www.prusa3d.com/product/original-prusa-mini-semi-assembled-3d-printer-4/"),), kinds=PRUSA),
    Model("prusa-xl", "Prusa", "XL", r"\bxl\b",
          (("page", "https://www.prusa3d.com/product/original-prusa-xl-3d-printer-3/"),), kinds=PRUSA),
    # Elegoo
    Model("elegoo-cc2", "Elegoo", "Centauri Carbon 2", r"\bcentauri carbon ?2\b|\bcc ?2\b",
          (("shop", ELEGOO, "centauri-carbon-2"), ("search", ELEGOO, "Centauri Carbon 2"))),
    Model("elegoo-cc", "Elegoo", "Centauri Carbon", r"\bcentauri carbon\b|\bcentauri\b",
          (("shop", ELEGOO, "centauri-carbon"), ("page", "https://www.elegoo.com/products/centauri-carbon"),
           ("search", ELEGOO, "Centauri Carbon"))),
    # Creality (stock firmware)
    Model("creality-k2-plus", "Creality", "K2 Plus", r"\bk2 ?plus\b",
          (("search", CREALITY, "K2 Plus Combo"),)),
    Model("creality-k2", "Creality", "K2", r"\bk2\b", (("search", CREALITY, "K2 Combo"),)),
    Model("creality-k1-max", "Creality", "K1 Max", r"\bk1 ?max\b", (("search", CREALITY, "K1 Max"),)),
    Model("creality-k1c", "Creality", "K1C", r"\bk1 ?c\b", (("search", CREALITY, "K1C"),)),
    Model("creality-k1", "Creality", "K1", r"\bk1\b", (("search", CREALITY, "K1 3D printer"),)),
    Model("creality-hi", "Creality", "Hi", r"\bhi\b", (("search", CREALITY, "Creality Hi Combo"),),
          kinds=("creality",)),
    Model("creality-ender3-v3", "Creality", "Ender-3 V3", r"\bender ?3 ?v3\b",
          (("search", CREALITY, "Ender-3 V3"),)),
    # Anycubic (the ACE Pro unit makes the Combo)
    Model("anycubic-kobra-s1-max", "Anycubic", "Kobra S1 Max", r"\bkobra ?s1 ?max\b",
          (("shop", ANYCUBIC, "kobra-s1-max-combo"), ("search", ANYCUBIC, "Kobra S1 Max"))),
    Model("anycubic-kobra-s1", "Anycubic", "Kobra S1", r"\bkobra ?s1\b",
          (("shop", ANYCUBIC, "kobra-s1-combo"), ("search", ANYCUBIC, "Kobra S1"))),
    Model("anycubic-kobra-3", "Anycubic", "Kobra 3", r"\bkobra ?3\b",
          (("shop", ANYCUBIC, "kobra-3-combo"), ("search", ANYCUBIC, "Kobra 3"))),
)

BY_KEY = {m.key: m for m in MODELS}
_BRAND_WORDS = re.compile(r"\b(bambu ?lab|bambulab|bambu|original|prusa research|creality|elegoo|anycubic|3d printer)\b")
_COMBO_WORDS = re.compile(r"\b(combo|ams|ace)\b")


def normalize(text: str) -> str:
    t = (text or "").lower().replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+ ]", " ", t)).strip()


def match(model_text: str, kind: str = "") -> Model | None:
    """The catalog model for a printer's model text ("Bambu Lab P1S Combo" → P1S), or None."""
    full = normalize(model_text)
    if not full:
        return None
    short = _BRAND_WORDS.sub(" ", full).strip()
    for m in MODELS:
        if m.kinds and kind and kind not in m.kinds and kind != "simulator":
            continue
        if re.search(m.pattern, short) or re.search(m.pattern, full):
            return m
    return None


def wants_combo(model_text: str, extra: dict | None = None) -> bool:
    """Combo picture when the model text says so or the printer reports an AMS / ACE unit."""
    if _COMBO_WORDS.search(normalize(model_text)):
        return True
    return bool((extra or {}).get("ams"))


def picture_key(m: Model, combo: bool) -> str:
    return f"{m.key}-combo" if combo and m.combo else m.key
