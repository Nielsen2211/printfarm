"""Where PrintFarm itself looks up the newest firmware (PrintFarm's computer has internet even when the
printers don't). Only makers that publish it openly:

- Bambu Lab: the firmware release history pages on wiki.bambulab.com (one per printer family). The offline
  update package itself is on bambulab.com's download page, which blocks programs, so the owner downloads it.
- Prusa (MK4/MK4S, MK3.9/3.5, XL, MINI, CORE One): GitHub releases of Prusa-Firmware-Buddy, with the .bbf file.

Klipper, OctoPrint and the printers that update from their own screen look for updates themselves.
Everything here is pure except ``fetch_latest`` (network), so it is easy to test.
"""
from __future__ import annotations

import html
import re

import httpx

HEADERS = {"User-Agent": "Mozilla/5.0 (PrintFarm; +self-hosted) firmware check",
           "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"}

WIKI = "https://wiki.bambulab.com/en"
# family: (match words in the model, release history page, firmware download page slug)
BAMBU_FAMILIES: dict[str, tuple[tuple[str, ...], str, str]] = {
    "h2d-pro": (("H2D PRO",), f"{WIKI}/h2d-pro/manual/firmware-release-history", "h2d-pro"),
    "h2d": (("H2D",), f"{WIKI}/h2d/manual/h2d-firmware-release-history", "h2d"),
    "h2s": (("H2S",), f"{WIKI}/h2s/manual/h2s-firmware-release-history", "h2s"),
    "h2c": (("H2C",), f"{WIKI}/h2c/manual/h2c-firmware-release-history", "h2c"),
    "p2s": (("P2S",), f"{WIKI}/p2s/manual/p2s-firmware-release-history", "p2s"),
    "x1e": (("X1E",), f"{WIKI}/x1/manual/X1E-firmware-release-history", "x1e"),
    "x1": (("X1",), f"{WIKI}/x1/manual/X1-X1C-firmware-release-history", "x1"),
    "p1": (("P1P", "P1S", "P1"), f"{WIKI}/p1/manual/p1p-firmware-release-history", "p1"),
    "a1-mini": (("A1 MINI", "A1MINI", "A1M"), f"{WIKI}/a1-mini/manual/a1-mini-firmware-release-history", "a1-mini"),
    "a1": (("A1",), f"{WIKI}/a1/manual/a1-firmware-release-history", "a1"),
}
BAMBU_DOWNLOAD = "https://bambulab.com/en/support/firmware-download/{slug}"
# Removable storage for the offline update: USB stick on the H2/P2 generation, microSD card before.
BAMBU_USB = {"h2d-pro", "h2d", "h2s", "h2c", "p2s"}

PRUSA_RELEASES = "https://api.github.com/repos/prusa3d/Prusa-Firmware-Buddy/releases/latest"
PRUSA_PAGE = "https://github.com/prusa3d/Prusa-Firmware-Buddy/releases/latest"
PRUSA_HELP = "https://help.prusa3d.com/article/firmware-updating-mini-mini-mk4-mk3-9-xl_2227"


def version_key(v: str) -> tuple[int, ...]:
    """"01.08.02.00" → (1, 8, 2, 0); "v6.4.0+123" → (6, 4, 0). Text after + or - is ignored."""
    v = str(v or "").strip().lstrip("vV").split("+")[0]
    v = re.split(r"-(?=[A-Za-z])", v)[0]
    return tuple(int(x) for x in re.findall(r"\d+", v)[:6])


def is_newer(latest: str | None, current: str | None) -> bool | None:
    """Whether ``latest`` is newer; None when either is unknown or unreadable."""
    a, b = version_key(latest or ""), version_key(current or "")
    if not a or not b:
        return None
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


# --------------------------------------------------------------------------- Bambu
def bambu_family(model: str) -> str | None:
    m = re.sub(r"[\s_-]+", " ", (model or "").upper()).replace("BAMBU LAB", "").strip()
    if not m:
        return None
    for fam, (words, _, _) in BAMBU_FAMILIES.items():
        if any(w in m or w.replace(" ", "") in m.replace(" ", "") for w in words):
            return fam
    return None


_DOTTED = re.compile(r"(?<![\d.])(\d{2})\.(\d{2})\.(\d{2})\.(\d{2})(?![\d.])")
_ANCHOR = re.compile(r"""id=["']h-(\d{2})(\d{2})(\d{2})(\d{2})-?(\d{8})?""")
_HEADING = re.compile(r"<h[1-4][^>]*>(.*?)</h[1-4]>", re.S | re.I)
_DATE = re.compile(r"(20\d{2})[-./]?(\d{2})[-./]?(\d{2})")


def parse_bambu_history(page: str) -> dict | None:
    """The newest printer firmware on a Bambu wiki release history page: {"version", "date"} or None.

    Releases are headings like "01.08.02.00 (20250320)" with anchors like ``h-01080200-20250320``.
    AMS firmware (00.xx.xx.xx) on the same page is left out."""
    found: list[tuple[tuple[int, ...], str, str]] = []
    for m in _ANCHOR.finditer(page):
        v = ".".join(m.group(i) for i in range(1, 5))
        d = m.group(5) or ""
        found.append((version_key(v), v, f"{d[:4]}-{d[4:6]}-{d[6:]}" if d else ""))
    for h in _HEADING.findall(page):
        text = html.unescape(re.sub(r"<[^>]+>", " ", h))
        for m in _DOTTED.finditer(text):
            v = ".".join(m.groups())
            dm = _DATE.search(text[m.end():])
            found.append((version_key(v), v, "-".join(dm.groups()) if dm else ""))
    found = [f for f in found if f[0] and f[0][0] >= 1]
    if not found:
        return None
    best = max(found, key=lambda f: (f[0], bool(f[2])))
    date = next((f[2] for f in found if f[0] == best[0] and f[2]), "")
    return {"version": best[1], "date": date}


def bambu_info(model: str) -> dict:
    """Links for a Bambu model: {"family", "notes_url", "download_url", "storage": "sd" | "usb"}."""
    fam = bambu_family(model)
    if not fam:
        return {"family": None, "notes_url": f"{WIKI}/home", "download_url": BAMBU_DOWNLOAD.format(slug="all"), "storage": "sd"}
    _, wiki, slug = BAMBU_FAMILIES[fam]
    return {"family": fam, "notes_url": wiki, "download_url": BAMBU_DOWNLOAD.format(slug=slug),
            "storage": "usb" if fam in BAMBU_USB else "sd"}


# --------------------------------------------------------------------------- Prusa
PRUSA_TOKENS = [  # model words → names in Prusa's .bbf file names, best first
    (("CORE ONE", "COREONE"), ("COREONE", "CORE_ONE")),
    (("MK4S",), ("MK4S", "MK4")),
    (("MK4",), ("MK4",)),
    (("MK3.9S",), ("MK3.9S", "MK3.9")),
    (("MK3.9",), ("MK3.9",)),
    (("MK3.5S",), ("MK3.5S", "MK3.5")),
    (("MK3.5",), ("MK3.5",)),
    (("XL",), ("XL",)),
    (("MINI",), ("MINI",)),
]


def prusa_tokens(model: str) -> tuple[str, ...]:
    m = (model or "").upper().replace("+", "")
    for words, tokens in PRUSA_TOKENS:
        if any(w in m for w in words):
            return tokens
    return ()


def pick_prusa_asset(assets: list[dict], model: str) -> dict | None:
    """The .bbf for this model among a release's assets (never a bootloader or debug build)."""
    tokens = prusa_tokens(model)
    if not tokens:
        return None
    files = [a for a in assets if str(a.get("name", "")).lower().endswith(".bbf")
             and not re.search(r"boot|debug|noboot", str(a.get("name", "")), re.I)]
    for tok in tokens:
        for a in files:
            parts = re.split(r"[_\s]+", str(a["name"]).upper().rsplit(".", 1)[0])
            if tok in parts:
                return a
    return None


def parse_prusa_release(rel: dict, model: str) -> dict | None:
    tag = str(rel.get("tag_name") or "")
    if not tag or rel.get("prerelease") or rel.get("draft"):
        return None
    asset = pick_prusa_asset(rel.get("assets") or [], model)
    return {"version": tag.lstrip("vV"), "date": str(rel.get("published_at") or "")[:10],
            "notes_url": rel.get("html_url") or PRUSA_PAGE,
            "file_url": asset.get("browser_download_url") if asset else "",
            "file_name": asset.get("name") if asset else "",
            "file_size": asset.get("size") if asset else None}


# --------------------------------------------------------------------------- network
def source_key(kind: str, model: str) -> str | None:
    """Which published source covers this printer (cache key), or None."""
    if kind == "bambu":
        fam = bambu_family(model)
        return f"bambu:{fam}" if fam else None
    if kind == "prusalink" and prusa_tokens(model):
        return f"prusa:{prusa_tokens(model)[0]}"
    return None


async def fetch_latest(kind: str, model: str, client: httpx.AsyncClient | None = None) -> dict | None:
    """The maker's newest firmware for this printer, or None when we can't know. Raises on network errors."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True)
    try:
        if kind == "bambu":
            info = bambu_info(model)
            if not info["family"]:
                return None
            r = await client.get(info["notes_url"])
            r.raise_for_status()
            latest = parse_bambu_history(r.text)
            return {**latest, **info} if latest else None
        if kind == "prusalink" and prusa_tokens(model):
            r = await client.get(PRUSA_RELEASES, headers={"Accept": "application/vnd.github+json"})
            r.raise_for_status()
            return parse_prusa_release(r.json(), model)
        return None
    finally:
        if own:
            await client.aclose()
