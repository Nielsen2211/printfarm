"""Build app/slicer/orca_profiles.json.gz from OrcaSlicer's profile folder.

    git clone --depth 1 --branch v2.5.3 --filter=blob:none --sparse https://github.com/OrcaSlicer/OrcaSlicer orca
    git -C orca sparse-checkout set resources/profiles
    python scripts/build_orca_catalog.py orca/resources/profiles 2.5.3

Run it again whenever ORCA_VERSION in app/slicer/engine.py changes.
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.slicer.profiles import build_catalog  # noqa: E402


def main():
    src, version = Path(sys.argv[1]), sys.argv[2]
    cat = build_catalog(src, version)
    out = Path(__file__).resolve().parents[1] / "app" / "slicer" / "orca_profiles.json.gz"
    data = json.dumps(cat, separators=(",", ":"), ensure_ascii=False).encode()
    out.write_bytes(gzip.compress(data, 9, mtime=0))
    print(f"{len(cat['machines'])} printers, {len(cat['processes'])} qualities, {len(cat['filaments'])} filaments,"
          f" {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
