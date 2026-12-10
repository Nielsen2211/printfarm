"""Which printer model is this, and where does its maker show a product photo?

Pure data + matching, no network. Each model lists *sources* tried in order by ``fetch.py``:

- ``("shop", base, handle)``: a Shopify store's ``/products/<handle>.js`` (product JSON with images and variants);
  for the combo variant the image of a variant whose title says Combo/AMS is used.
- ``("search", base, query)``: a Shopify store's ``/search/suggest.json`` (handles change, searches keep working).
- ``("page", url)``: any web page; its ``og:image`` / ``twitter:image`` is used.

The photos are never shipped with Spoolmill: each install downloads them from the maker for its own printers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BAMBU = "https://eu.store.bambulab.com"  # moved off Shopify in 2026: only its product pages' og:image still work
BAMBU_SITE = "https://bambulab.com/en"
BAMBU_NAV = "https://portal.bblmw.com/nav/product"  # the product shots in bambulab.com's menu: front view, no text
BAMBU_IMG = "https://store.bblcdn.eu/s8"
CREALITY = "https://store.creality.com"
CREALITY_IMG = "https://cdn.shopify.com/s/files/1/0893/0603/8637/files"
ELEGOO = "https://us.elegoo.com"
ELEGOO_IMG = "https://cdn.shopify.com/s/files/1/0684/4792/8423/files"
ANYCUBIC = "https://store.anycubic.com"
ANYCUBIC_IMG = "https://cdn.shopify.com/s/files/1/0245/5519/2380/files"
PRUSA_IMG = "https://www.prusa3d.com/content/images/product"
PRUSA = ("prusalink", "octoprint", "moonraker")

# ("image", url) sources were picked by hand (2026-12-10, Rasmus): the printer seen from the front, alone, without
# "Sale" or award badges. They come first; the shop and page sources after them are the fallback when a maker
# changes its files. Check them again when a picture goes missing (see README in this folder).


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


def _bambu(key, name, pattern, handle, combo="", combo_handle="", image="", site=""):
    combo_src = ((("shop", BAMBU, combo_handle),) if combo_handle else ()) + ((("search", BAMBU, combo),) if combo else ())
    src = ((("image", image),) if image else ()) + ((("page", f"{BAMBU_SITE}/{site}"),) if site else ()) + (
        ("page", f"{BAMBU}/products/{handle}"),)
    return Model(key, "Bambu Lab", name, pattern, src, combo, combo_src, ("bambu",))


def _img(base, name):
    return ("image", f"{base}/{name}")


MODELS: tuple[Model, ...] = (
    # Bambu Lab: the AMS turns a printer into the "Combo" (the printer reports its AMS, so this is automatic)
    _bambu("bambu-x1e", "X1E", r"\bx1 ?e\b", "x1e", image=f"{BAMBU_NAV}/X1E.png", site="x1e"),
    _bambu("bambu-x1c", "X1 Carbon", r"\bx1 ?c\b|\bx1 carbon\b|\bx1\b", "x1-carbon", "X1 Carbon Combo",
           image=f"{BAMBU_NAV}/X1C.png", site="x1"),
    _bambu("bambu-p1p", "P1P", r"\bp1 ?p\b", "p1p", image=f"{BAMBU_NAV}/P1P.png"),
    _bambu("bambu-p1s", "P1S", r"\bp1 ?s\b", "p1s", "P1S Combo", image=f"{BAMBU_NAV}/P1S.png", site="p1"),
    _bambu("bambu-p2s", "P2S", r"\bp2 ?s\b", "p2s", "P2S Combo", image=f"{BAMBU_NAV}/P2S-qw75b7il1t.png", site="p2s"),
    _bambu("bambu-p3c", "P3C", r"\bp3 ?c\b", "p3c", image=f"{BAMBU_IMG}/qktwm/e1025dc558734e55bc95810298c02256/1-1-compressed.jpg"),
    _bambu("bambu-a1-mini", "A1 mini", r"\ba1 ?mini\b|\ba1m\b", "a1-mini", "A1 mini Combo",
           image=f"{BAMBU_NAV}/A1mini.png", site="a1-mini"),
    _bambu("bambu-a1", "A1", r"\ba1\b", "a1", "A1 Combo", image=f"{BAMBU_NAV}/A1.png", site="a1"),
    _bambu("bambu-a2l", "A2L", r"\ba2 ?l\b", "a2l", image=f"{BAMBU_NAV}/a2l-hl38wbwrmum.png", site="a2l"),
    _bambu("bambu-h2d-pro", "H2D Pro", r"\bh2 ?d ?pro\b", "h2d-pro", image=f"{BAMBU_NAV}/H2DPro-5a38e9b33641a8.png"),
    _bambu("bambu-h2d", "H2D", r"\bh2 ?d\b", "h2d", "H2D Combo", image=f"{BAMBU_NAV}/H2D-d64281665b97b.png", site="h2d"),
    _bambu("bambu-h2s", "H2S", r"\bh2 ?s\b", "h2s", "H2S Combo", image=f"{BAMBU_NAV}/h2s-xpubc97t53.png", site="h2s"),
    _bambu("bambu-h2c", "H2C", r"\bh2 ?c\b", "h2c", "H2C Combo", image=f"{BAMBU_NAV}/h2c-h2e4s63566c.png", site="h2c"),
    _bambu("bambu-h3c", "H3C", r"\bh3 ?c\b", "h3c", image=f"{BAMBU_IMG}/qmpte/36fb1f7eb27c4ab09551a04786329adb/1-1-compressed.jpg"),
    _bambu("bambu-x2d", "X2D", r"\bx2 ?d\b", "x2d", image=f"{BAMBU_IMG}/default/f77bb60764d64a0d81500f107fc83283/1.jpg"),
    # Prusa (not a Shopify store: the product page's og:image, which often carries a "Sale" badge, so pinned first)
    Model("prusa-core-one-l", "Prusa", "CORE One L", r"\bcore ?one ?l\b|\bcoreone ?l\b",
          (_img(PRUSA_IMG, "29e113c0-c219-4ec0-ad69-3de60713e741.jpg"),
           ("page", "https://www.prusa3d.com/product/prusa-core-one-l-2/")), kinds=PRUSA),
    # the CORE One's own shots all carry badges right now; the CORE One L looks the same from the front
    Model("prusa-core-one", "Prusa", "CORE One", r"\bcore ?one\b|\bcoreone\b",
          (_img(PRUSA_IMG, "29e113c0-c219-4ec0-ad69-3de60713e741.jpg"),
           ("page", "https://www.prusa3d.com/product/prusa-core-one/")), kinds=PRUSA),
    Model("prusa-mk4s", "Prusa", "MK4S", r"\bmk4 ?s\b",
          (_img(PRUSA_IMG, "780669df-2d23-4e3b-86b5-c595f0d067b2.jpg"),
           ("page", "https://www.prusa3d.com/product/original-prusa-mk4s-3d-printer/"))),
    Model("prusa-mk4", "Prusa", "MK4", r"\bmk4\b",
          (_img(PRUSA_IMG, "780669df-2d23-4e3b-86b5-c595f0d067b2.jpg"),
           ("page", "https://www.prusa3d.com/product/original-prusa-mk4-3d-printer/"))),
    Model("prusa-mk3", "Prusa", "MK3S+", r"\bmk3",
          (("page", "https://www.prusa3d.com/product/original-prusa-i3-mk3s-kit-3/"),)),
    Model("prusa-mini", "Prusa", "MINI+", r"\bmini\b",
          (_img(PRUSA_IMG, "26657e9f-4bc2-430f-944b-225dc9f5baaf.jpg"),
           ("page", "https://www.prusa3d.com/product/original-prusa-mini-semi-assembled-3d-printer-4/")), kinds=PRUSA),
    Model("prusa-xl", "Prusa", "XL", r"\bxl\b",
          (("page", "https://www.prusa3d.com/product/original-prusa-xl-single-toolhead-3d-printer/"),), kinds=PRUSA),
    # Elegoo
    Model("elegoo-cc2", "Elegoo", "Centauri Carbon 2", r"\bcentauri carbon ?2\b|\bcc ?2\b",
          (_img(ELEGOO_IMG, "Centauri_Carbon_2-_-Front.jpg"),
           ("shop", ELEGOO, "centauri-carbon-2"), ("search", ELEGOO, "Centauri Carbon 2"))),
    Model("elegoo-cc", "Elegoo", "Centauri Carbon", r"\bcentauri carbon\b|\bcentauri\b",
          (("page", "https://www.elegoo.com/products/centauri-carbon"), ("search", ELEGOO, "Centauri Carbon"))),
    Model("elegoo-neptune4-max", "Elegoo", "Neptune 4 Max", r"\bneptune ?4 ?max\b",
          (("shop", ELEGOO, "neptune-4-max-fdm-3d-printer"),)),
    Model("elegoo-neptune4-plus", "Elegoo", "Neptune 4 Plus", r"\bneptune ?4 ?plus\b",
          (("shop", ELEGOO, "neptune-4-plus-fdm-3d-printer"),)),
    Model("elegoo-neptune4-pro", "Elegoo", "Neptune 4 Pro", r"\bneptune ?4 ?pro\b",
          (("shop", ELEGOO, "elegoo-neptune-4-pro-fdm-3d-printer"),)),
    # Creality (stock firmware). Creality only shows its printers at an angle.
    Model("creality-k2-pro", "Creality", "K2 Pro", r"\bk2 ?pro\b",
          (("page", f"{CREALITY}/products/k2-pro-combo-3d-printer"), ("search", CREALITY, "K2 Pro"))),
    Model("creality-k2-plus", "Creality", "K2 Plus", r"\bk2 ?plus\b",
          (("page", f"{CREALITY}/products/creality-k2-plus-3d-printer"), ("search", CREALITY, "K2 Plus Combo"))),
    Model("creality-k2", "Creality", "K2", r"\bk2\b",
          (_img(CREALITY_IMG, "K2_-_1_d3638ad8-8f17-48c9-98c9-7fa125c5dd07.png"), ("search", CREALITY, "K2 Combo"))),
    Model("creality-k1-max", "Creality", "K1 Max", r"\bk1 ?max\b",
          (_img(CREALITY_IMG, "k1MAX-01-01.png"), ("search", CREALITY, "K1 Max"))),
    Model("creality-k1c", "Creality", "K1C", r"\bk1 ?c\b",
          (_img(CREALITY_IMG, "K1C_1_2.png"), ("search", CREALITY, "K1C"))),
    Model("creality-k1", "Creality", "K1", r"\bk1\b",
          (_img(CREALITY_IMG, "K1-_02-2_b16f885a-40a3-4706-abef-0c2fca9e3f6d.png"), ("search", CREALITY, "K1 3D printer"))),
    Model("creality-hi", "Creality", "Hi", r"\bhi\b",
          (("page", f"{CREALITY}/products/creality-hi-combo-3d-printer"), ("search", CREALITY, "Creality Hi Combo")),
          kinds=("creality",)),
    Model("creality-ender5-max", "Creality", "Ender-5 Max", r"\bender ?5 ?max\b",
          (("page", f"{CREALITY}/products/ender-5-max-3d-printer"),)),
    Model("creality-ender3-v3", "Creality", "Ender-3 V3", r"\bender ?3 ?v3\b",
          (_img(CREALITY_IMG, "Ender-3_V3_SE_03_d34494e6-bda2-4c37-831d-43310eee5762.png"), ("search", CREALITY, "Ender-3 V3"))),
    # Anycubic (the ACE Pro unit makes the Combo)
    Model("anycubic-kobra-s1-max", "Anycubic", "Kobra S1 Max", r"\bkobra ?s1 ?max\b",
          (_img(ANYCUBIC_IMG, "S1M_3ff45c1a-59a6-4188-9ac8-8755658a6a06.jpg"),
           ("shop", ANYCUBIC, "kobra-s1-max"), ("search", ANYCUBIC, "Kobra S1 Max"))),
    Model("anycubic-kobra-s1", "Anycubic", "Kobra S1", r"\bkobra ?s1\b",
          (("shop", ANYCUBIC, "kobra-s1-ace-2-pro-combo-3d-printer"), ("search", ANYCUBIC, "Kobra S1"))),
    Model("anycubic-kobra-3-max", "Anycubic", "Kobra 3 Max", r"\bkobra ?3 ?max\b",
          (_img(ANYCUBIC_IMG, "K3MV2.jpg"), ("shop", ANYCUBIC, "kobra-3-max-v2-3d-printer"))),
    Model("anycubic-kobra-3", "Anycubic", "Kobra 3", r"\bkobra ?3\b",
          (("search", ANYCUBIC, "Kobra 3"),)),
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
