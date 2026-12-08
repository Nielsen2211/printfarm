"""Search the community filament database (SpoolmanDB, MIT licence: https://github.com/Donkie/SpoolmanDB)
when adding a spool: maker, colour, density, weights, empty spool weight and temperatures in one pick.

The list (~50,000 filaments) is downloaded once into the data folder and refreshed weekly, only when
someone searches. Without internet, the search still finds the owner's own filament types.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

import httpx

from ..queue.search import Matcher, index_text, normalize, words

log = logging.getLogger(__name__)

URL = os.environ.get("SPOOLMILL_FILAMENT_DB_URL", "https://donkie.github.io/SpoolmanDB/filaments.json")
REFRESH_S = 7 * 86400
RETRY_S = 6 * 3600
MAX_BYTES = 80 * 1024 * 1024


def _compact(f: dict) -> dict | None:
    try:
        hexes = [("#" + h.lstrip("#")).lower() for h in (f.get("color_hexes") or []) if h]
        hx = f.get("color_hex") or (hexes[0] if hexes else "")
        return {
            "id": str(f["id"]), "maker": str(f.get("manufacturer") or ""), "name": str(f.get("name") or ""),
            "material": str(f.get("material") or ""), "density": float(f.get("density") or 0) or None,
            "weight": float(f.get("weight") or 0) or None, "spool_weight": f.get("spool_weight"),
            "spool_type": f.get("spool_type"), "diameter": float(f.get("diameter") or 1.75),
            "color_hex": ("#" + hx.lstrip("#")).lower()[:7] if hx else "", "color_hexes": hexes if len(hexes) > 1 else [],
            "multi_color": f.get("multi_color_direction") or "", "extruder_temp": f.get("extruder_temp"),
            "bed_temp": f.get("bed_temp"), "finish": f.get("finish") or "",
        }
    except (KeyError, TypeError, ValueError):
        return None


def search_key(maker: str, name: str, material: str, *rest: str) -> str:
    """Forgiving search text (queue/search.py: any case, accents, punctuation, small typos), plus the maker and the
    material written together, so "bambulab", "bambu-lab" and "Bambu Lab" all find Bambu Lab, "placf" finds PLA-CF."""
    joined = [normalize(x).replace(" ", "") for x in (maker, material) if x]
    return index_text(f"{maker} {name} {material}", " ".join(joined), *rest)


class FilamentDB:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "filament_db" / "filaments.json"
        self._items: list[dict] | None = None
        self._keys: list[str] = []
        self._vocab: set[str] = set()
        self._mtime = 0.0
        self._task: asyncio.Task | None = None
        self._failed_at = 0.0
        self._used_at = 0.0
        self.error = ""

    # ---- file ------------------------------------------------------------
    def status(self) -> dict:
        have = self.path.exists()
        return {"available": have, "updated_at": self.path.stat().st_mtime if have else None,
                "loading": bool(self._task and not self._task.done()), "error": self.error,
                "count": len(self._items) if self._items is not None else None}

    def _load(self):
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if self._items is not None and mtime == self._mtime:
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            log.warning("filament database file is unreadable")
            return
        items = [c for c in (_compact(f) for f in raw if isinstance(f, dict)) if c]
        self._items, self._mtime = items, mtime
        self._keys = [search_key(i["maker"], i["name"], i["material"]) for i in items]
        self._vocab = {w for k in self._keys for w in words(k.replace("\x1f", " "))}

    async def download(self):
        try:
            async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
                r = await c.get(URL)
                r.raise_for_status()
                if len(r.content) > MAX_BYTES:
                    raise ValueError("too big")
                data = r.json()
                if not isinstance(data, list):
                    raise ValueError("not a list")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), "utf-8")
            tmp.replace(self.path)
            self.error = ""
            self._load()
        except Exception as e:  # noqa: BLE001
            self._failed_at = time.time()
            self.error = "offline"
            log.info("could not download the filament database: %s", e)

    def refresh_if_old(self):
        """Start a download in the background when the file is missing or a week old."""
        if self._task and not self._task.done():
            return
        if time.time() - self._failed_at < RETRY_S:
            return
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            age = REFRESH_S + 1
        if age > REFRESH_S:
            try:
                self._task = asyncio.get_running_loop().create_task(self.download())
            except RuntimeError:
                pass

    # ---- search ------------------------------------------------------------
    def forget_if_idle(self, idle_s: float = 900):
        """The list takes some memory (a Raspberry Pi has little): let it go when nobody searched for a while."""
        if self._items is not None and time.time() - self._used_at > idle_s:
            self._items, self._keys, self._vocab, self._mtime = None, [], set(), 0.0

    def search(self, q: str, limit: int = 30, diameter: float | None = None) -> list[dict]:
        self._used_at = time.time()
        self._load()
        if not self._items:
            return []
        m = Matcher(q, self._vocab)
        if not m.want:
            return []
        hits = []
        for item, key in zip(self._items, self._keys):
            s = m.score(key)
            if s is not None:
                hits.append(((-s, 0 if diameter is None or abs(item["diameter"] - diameter) < 0.01 else 1, len(item["name"])), item))
        hits.sort(key=lambda h: h[0])
        return [h[1] for h in hits[:limit]]

    def makers(self) -> list[str]:
        """Every maker in the database, for the brand list in the add-spool form."""
        self._used_at = time.time()
        self._load()
        return sorted({i["maker"] for i in self._items or [] if i["maker"]}, key=str.lower)

    def maker_info(self, name: str) -> dict:
        """What a maker makes, to fill in the add-spool form when the brand is picked: its materials (most
        filaments first) and the usual diameter, net weight and empty spool weight."""
        self._used_at = time.time()
        self._load()
        key = (name or "").strip().lower()
        rows = [i for i in self._items or [] if i["maker"].lower() == key]
        if not rows:
            return {"materials": []}

        def common(field):
            vals = [r[field] for r in rows if r.get(field) not in (None, "")]
            return max(set(vals), key=vals.count) if vals else None

        mats: dict[str, int] = {}
        for r in rows:
            if r["material"]:
                mats[r["material"]] = mats.get(r["material"], 0) + 1
        return {"materials": [m for m, _ in sorted(mats.items(), key=lambda x: -x[1])],
                "diameter": common("diameter"), "net_weight_g": common("weight"), "empty_spool_g": common("spool_weight")}

    def get(self, ext_id: str) -> dict | None:
        self._used_at = time.time()
        self._load()
        for item in self._items or []:
            if item["id"] == ext_id:
                return item
        return None
