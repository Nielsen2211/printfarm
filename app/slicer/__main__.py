"""Command line for the installers:

    python -m app.slicer check              exit 0 when this computer can run OrcaSlicer, else print why
    python -m app.slicer packages apt|dnf|pacman   the system packages OrcaSlicer needs
    python -m app.slicer install --data DIR download and unpack OrcaSlicer into DIR/slicer (the app's data folder)
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from .engine import APT_PACKAGES, ORCA_VERSION, Engine, SlicerError, check_platform

PACKAGES = {
    "apt": APT_PACKAGES,
    "dnf": "gtk3 webkit2gtk4.1 libsoup3 gstreamer1-plugins-base libsecret mesa-libGL mesa-libEGL mesa-libGLU "
           "libglvnd-opengl libSM libICE libxkbcommon",
    "pacman": "gtk3 webkit2gtk-4.1 libsoup3 gst-plugins-base-libs libsecret mesa glu libglvnd libsm libice libxkbcommon",
    "zypper": "libgtk-3-0 libwebkit2gtk-4_1-0 libsoup-3_0-0 gstreamer-plugins-base libsecret-1-0 Mesa-libGL1 "
              "Mesa-libEGL1 libGLU1 libOpenGL0 libSM6 libICE6 libxkbcommon0",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.slicer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("packages")
    p.add_argument("manager", choices=sorted(PACKAGES))
    i = sub.add_parser("install")
    i.add_argument("--data", default="data")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        ok, why = check_platform()
        if not ok:
            print(why)
        return 0 if ok else 1
    if a.cmd == "packages":
        print(PACKAGES[a.manager])
        return 0
    eng = Engine(Path(a.data))
    print(f"Downloading OrcaSlicer {ORCA_VERSION} …", flush=True)
    try:
        asyncio.run(eng.install())
    except SlicerError as e:
        print(e)
        return 1
    print(f"OrcaSlicer {ORCA_VERSION} is in {eng.own_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
