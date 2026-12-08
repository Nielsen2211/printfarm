"""OrcaSlicer's printer, quality and filament presets as a small catalog.

OrcaSlicer releases ship their presets as a binary cache, so Spoolmill carries its own list
(``orca_profiles.json.gz``, made by ``scripts/build_orca_catalog.py`` from OrcaSlicer's source tree for the
pinned version). When an OrcaSlicer install has the JSON tree (source builds, most Linux packages) the
catalog is built from that instead, so the names always match the slicer that runs.

Catalog shape (short keys keep the file small):
    {"version": "2.5.3",
     "machines":  [{"n": name, "v": vendor, "m": printer_model, "z": nozzle, "dp": default quality, "df": [default filaments],
                   "b": [x0, y0, width, depth, height] of the bed or null}],
     "processes": [{"n": name, "lh": layer height, "c": [machine index, ...]}],
     "filaments": [{"n": name, "t": type, "c": [machine index, ...] | null (any printer)}]}
"""
from __future__ import annotations

import gzip
import json
import logging
import re
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)

BUNDLED = Path(__file__).with_name("orca_profiles.json.gz")
LIBRARY = "OrcaFilamentLibrary"


def _first(v):
    if isinstance(v, list):
        return v[0] if v else None
    return v


def _num(v):
    try:
        return float(_first(v))
    except (TypeError, ValueError):
        return None


def _load_vendor(root: Path, vendor: str) -> dict[str, dict]:
    """name -> raw preset (with ``_type``) for every preset the vendor manifest lists."""
    try:
        manifest = json.loads((root / f"{vendor}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for key, typ in (("machine_list", "machine"), ("process_list", "process"), ("filament_list", "filament")):
        for entry in manifest.get(key) or []:
            try:
                data = json.loads((root / vendor / entry["sub_path"]).read_text(encoding="utf-8"))
            except (OSError, ValueError, KeyError):
                continue
            data["_type"] = typ
            out[data.get("name") or entry.get("name")] = data
    return out


def _resolver(own: dict[str, dict], base: dict[str, dict]):
    cache: dict[str, dict] = {}

    def resolve(name: str, depth: int = 0) -> dict:
        if name in cache:
            return cache[name]
        raw = own.get(name) or base.get(name)
        if raw is None or depth > 20:
            return {}
        parent = raw.get("inherits")
        merged = dict(resolve(parent, depth + 1)) if parent else {}
        merged.update(raw)
        cache[name] = merged
        return merged
    return resolve


def _cond_ok(cond: str, m: dict) -> bool | None:
    """Evaluate a simple ``compatible_printers_condition`` (what Prusa's presets use) against a machine
    config. None when the condition has a form we don't understand."""
    def term(t: str) -> bool | None:
        t = t.strip()
        neg = t.startswith("not ")
        if neg:
            t = t[4:].strip()
        r = None
        mm = re.fullmatch(r"(\w+)\s*(=~|!~)\s*/(.*)/", t)
        if mm:
            hit = re.search(mm.group(3), str(_first(m.get(mm.group(1))) or ""), re.S) is not None
            r = hit if mm.group(2) == "=~" else not hit
        mm = mm or None
        if r is None:
            mm = re.fullmatch(r"(\w+)(?:\[(\d+)\])?\s*(==|!=|<=|>=|<|>)\s*\"?([^\"]*)\"?", t)
            if mm:
                v = m.get(mm.group(1))
                if isinstance(v, list):
                    v = v[int(mm.group(2) or 0)] if len(v) > int(mm.group(2) or 0) else None
                a, b = _num(v), _num(mm.group(4))
                if a is None or b is None:
                    a, b = str(v or ""), mm.group(4)
                r = {"==": a == b, "!=": a != b, "<=": a <= b, ">=": a >= b, "<": a < b, ">": a > b}[mm.group(3)]
        if r is None and re.fullmatch(r"\w+", t):
            r = str(_first(m.get(t)) or "0") not in ("0", "", "false")
        return None if r is None else (not r if neg else r)
    if "(" in cond:
        return None
    any_or = []
    for part in re.split(r"\s+or\s+", cond):
        vals = [term(x) for x in re.split(r"\s+and\s+", part)]
        if any(v is None for v in vals):
            return None
        any_or.append(all(vals))
    return any(any_or)


def _bed(c: dict) -> list | None:
    """[x0, y0, width, depth, height] in mm from printable_area / printable_height."""
    pts = []
    for p in c.get("printable_area") or []:
        try:
            x, y = str(p).lower().split("x")
            pts.append((float(x), float(y)))
        except ValueError:
            continue
    if len(pts) < 3:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    h = _num(c.get("printable_height")) or 0
    return [round(min(xs), 2), round(min(ys), 2), round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2), round(h, 2)]


def build_catalog(root: Path, version: str) -> dict:
    """Read an OrcaSlicer ``resources/profiles`` folder (the JSON tree) into the catalog."""
    root = Path(root)
    library = _load_vendor(root, LIBRARY)
    vendors = sorted(p.stem for p in root.glob("*.json") if p.stem != LIBRARY and (root / p.stem).is_dir())
    machines: list[dict] = []
    m_index: dict[str, int] = {}
    m_conf: list[tuple[str, dict]] = []
    processes: dict[str, dict] = {}
    filaments: dict[str, dict] = {}
    per_vendor = []
    for vendor in vendors:
        own = _load_vendor(root, vendor)
        if not own:
            continue
        resolve = _resolver(own, library)
        per_vendor.append((vendor, own, resolve))
        for name, raw in own.items():
            if raw["_type"] != "machine" or str(raw.get("instantiation", "true")).lower() != "true":
                continue
            c = resolve(name)
            if c.get("printer_technology", "FFF") != "FFF":
                continue
            m_index[name] = len(machines)
            m_conf.append((vendor, c))
            df = c.get("default_filament_profile") or []
            machines.append({"n": name, "v": vendor, "m": c.get("printer_model") or "",
                             "z": _num(c.get("nozzle_diameter")), "dp": c.get("default_print_profile") or "",
                             "df": df if isinstance(df, list) else [df], "b": _bed(c)})

    def compat(c: dict, vendor: str | None = None):
        lst = c.get("compatible_printers") or []
        cond = (c.get("compatible_printers_condition") or "").strip()
        if not lst and cond and vendor:
            ok = [i for i, (v, mc) in enumerate(m_conf) if v == vendor and _cond_ok(cond, mc)]
            return ok
        if not lst:
            return None
        return sorted({m_index[x] for x in lst if x in m_index})

    for vendor, own, resolve in per_vendor:
        for name, raw in own.items():
            if str(raw.get("instantiation", "true")).lower() != "true" or raw["_type"] == "machine":
                continue
            c = resolve(name)
            cp = compat(c, vendor)
            if raw["_type"] == "process":
                if not cp:
                    continue      # a quality without a printer list is a template
                p = processes.setdefault(name, {"n": name, "lh": _num(c.get("layer_height")), "c": []})
                p["c"] = sorted(set(p["c"]) | set(cp))
            else:
                if cp == []:
                    continue      # only for printers we don't know
                f = filaments.setdefault(name, {"n": name, "t": str(_first(c.get("filament_type")) or ""), "c": []})
                f["c"] = None if cp is None or f["c"] is None else sorted(set(f["c"]) | set(cp))
    lib_resolve = _resolver(library, {})
    for name, raw in library.items():
        if raw["_type"] != "filament" or str(raw.get("instantiation", "true")).lower() != "true" or name in filaments:
            continue
        c = lib_resolve(name)
        cp = compat(c)
        if cp == []:
            continue
        filaments[name] = {"n": name, "t": str(_first(c.get("filament_type")) or ""), "c": cp}
    return {"version": version, "machines": machines,
            "processes": sorted(processes.values(), key=lambda p: (p["lh"] or 0, p["n"])),
            "filaments": sorted(filaments.values(), key=lambda f: f["n"].casefold())}


@lru_cache(maxsize=4)
def load_catalog(profiles_dir: str | None = None) -> dict:
    """The catalog for an install's profile folder when it has the JSON tree, otherwise the bundled one."""
    if profiles_dir:
        root = Path(profiles_dir)
        if (root / "BBL.json").is_file() or any(root.glob("*/machine")):
            try:
                cat = build_catalog(root, "local")
                if cat["machines"]:
                    return cat
            except Exception:  # noqa: BLE001
                log.exception("could not read OrcaSlicer profiles in %s", root)
    try:
        return json.loads(gzip.decompress(BUNDLED.read_bytes()))
    except (OSError, ValueError):
        return {"version": "", "machines": [], "processes": [], "filaments": []}


# ---------------------------------------------------------------- helpers for the app
def short_name(name: str) -> str:
    """'0.20mm Standard @BBL X1C' -> '0.20mm Standard'; 'Generic PLA @System' -> 'Generic PLA'."""
    return re.sub(r"\s*@.*$", "", name or "").strip() or name


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


BRAND_WORDS = {"bambu": "bambu lab", "bbl": "bambu lab", "prusa": "prusa", "creality": "creality", "elegoo": "elegoo",
               "anycubic": "anycubic", "voron": "voron", "qidi": "qidi", "sovol": "sovol", "flashforge": "flashforge"}


FILLER = {"original", "prusa", "bambu", "lab", "bambulab", "creality", "elegoo", "anycubic", "3d", "printer", "the",
          "qidi", "sovol", "flashforge", "voron", "artillery", "kingroon", "tech"}


ALIASES = {"x1c": "x1 carbon", "x1 c": "x1 carbon", "a1m": "a1 mini", "a1 m": "a1 mini", "cc": "centauri carbon",
           "mk4is": "mk4", "mk3 5": "mk3 5", "coreone": "core one"}


def match_machines(cat: dict, model: str, brand: str = "", nozzle: float | None = None) -> list[int]:
    """Machine indices that fit a printer's reported model, best first (0.4 nozzle first unless told)."""
    want = _norm(model)
    want = ALIASES.get(want, want)
    if not want:
        return []
    b = _norm(BRAND_WORDS.get((brand or "").lower(), brand))
    scored = []
    for i, m in enumerate(cat["machines"]):
        pm = _norm(m["m"] or m["n"])
        words = want.split()
        # every word of the reported model must be in the preset's model ("P1S" in "bambu lab p1s"),
        # apart from maker words ("Original Prusa MK4" -> "Prusa MK4")
        have = pm.split()
        tail = [w for w in words if w not in have and w not in FILLER]
        if tail or not any(w in have for w in words):
            continue
        extra = len(pm.split()) - len(words)
        score = 100 - 3 * extra
        if b and b.split()[0] in pm:
            score += 5
        if nozzle:
            score += 20 if m["z"] and abs(m["z"] - nozzle) < 0.01 else -20
        elif m["z"]:
            score += 10 if abs(m["z"] - 0.4) < 0.01 else 0
        scored.append((-score, m["n"], i))
    return [i for _, _, i in sorted(scored)]


def processes_for(cat: dict, mi: int) -> list[dict]:
    return [p for p in cat["processes"] if mi in p["c"]]


def filaments_for(cat: dict, mi: int) -> list[dict]:
    own = [f for f in cat["filaments"] if f["c"] is not None and mi in f["c"]]
    anyp = [f for f in cat["filaments"] if f["c"] is None]
    return own + anyp


def pick_filament(cat: dict, mi: int, ftype: str = "", brand_hint: str = "") -> str:
    """Best filament preset name for a machine and a filament type (e.g. 'PETG' from the AMS)."""
    fils = filaments_for(cat, mi)
    m = cat["machines"][mi]
    t = (ftype or "").upper().strip()
    if not t:
        for d in m.get("df") or []:
            if any(f["n"] == d for f in fils):
                return d
        t = "PLA"
    same = [f for f in fils if f["t"].upper() == t]
    if not same:
        same = [f for f in fils if f["t"].upper().startswith(t.split("-")[0].split(" ")[0])]
    if not same:
        return (m.get("df") or [""])[0] or (fils[0]["n"] if fils else "")

    def rank(f):
        n = f["n"].lower()
        return (0 if brand_hint and brand_hint.lower() in n else 1,
                0 if f["c"] is not None else 1,           # made for this printer first
                0 if n.startswith("generic") else 1 if "basic" in n else 2,
                len(n))
    return sorted(same, key=rank)[0]["n"]


def layer_height(p: dict) -> float | None:
    """A quality's layer height, from the catalog or its name ("0.20mm Standard @...")."""
    if p.get("lh"):
        return p["lh"]
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*mm", p["n"])
    return float(m.group(1)) if m else None


def quality_levels(procs: list[dict], default: str) -> dict[str, str]:
    """Three plain choices, Fast / Normal / Fine, picked from the printer's own qualities.
    Normal is the printer's default quality; Fast the nearest thicker layers, Fine the nearest thinner.
    A level is left out when the printer has nothing thicker or thinner."""
    known = [(layer_height(p), p["n"]) for p in procs]
    known = [(lh, n) for lh, n in known if lh]
    if not known:
        return {}
    normal = next(((lh, n) for lh, n in known if n == default), None)
    if normal is None:
        mid = sorted(known)[len(known) // 2]
        normal = min(known, key=lambda x: (abs(x[0] - 0.2), x != mid))
    out = {"normal": normal[1]}

    def plain(n: str) -> int:         # prefer the vendor's "Standard"/"Optimal"/"Draft" over "Strength" & co
        low = n.lower()
        return 0 if any(w in low for w in ("standard", "optimal", "draft", "fine", "quality", "speed")) else 1
    thicker = [(lh, n) for lh, n in known if lh > normal[0] + 1e-6 and lh <= normal[0] * 1.8]
    thinner = [(lh, n) for lh, n in known if lh < normal[0] - 1e-6 and lh >= normal[0] * 0.4]
    if thicker:
        out["fast"] = min(thicker, key=lambda x: (abs(x[0] - normal[0] * 1.4), plain(x[1]), x[1]))[1]
    if thinner:
        out["fine"] = min(thinner, key=lambda x: (abs(x[0] - normal[0] * 0.6), plain(x[1]), x[1]))[1]
    return out


def _words(s: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9+]+", (s or "").lower()) if w}


def match_filament(cat: dict, mi: int, brand: str, product: str, material: str) -> tuple[str, bool]:
    """The preset for a real spool: the maker's own OrcaSlicer preset when there is one (Polymaker PolyTerra,
    eSUN PLA+, Bambu PLA Matte, ...), else the generic one for the material.
    Returns (preset name, True when it is the maker's own)."""
    fils = filaments_for(cat, mi)
    t = (material or "PLA").upper().strip()
    same = [f for f in fils if f["t"].upper() == t] or \
        [f for f in fils if f["t"].upper().startswith(t.split("-")[0].split(" ")[0])]
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    keys = {k for k in (norm(brand or ""), norm((brand or "").split(" ")[0])) if len(k) >= 3}
    line = norm((product or "").split(" ")[0]) if product else ""
    line = line if len(line) >= 4 and line not in norm(material or "") else ""
    mine = _words(product) - _words(material) - _words(brand)

    def ours(f) -> bool:
        head = f["n"].split(" @")[0]
        return any(norm(head).startswith(k) for k in keys) or (line and norm(head.split(" ")[0]) == line)
    own = [f for f in same if ours(f)]
    if not mine:      # the spool only says maker + material: only the maker's plain preset ("eSUN PLA"), not a special one
        plain = _words(material) | _words(brand)
        own = [f for f in own if not (_words(f["n"].split(" @")[0]) - plain)]
    if own:
        def score(f):
            have = _words(f["n"].split(" @")[0]) - _words(brand)
            return (-len(mine & have), len(have - mine - _words(material)), 0 if f["c"] is not None else 1, len(f["n"]))
        return sorted(own, key=score)[0]["n"], True
    return pick_filament(cat, mi, material or ""), False
