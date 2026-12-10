"""Command line for checks and CI: ``python -m app.gridfinity install <data dir>`` installs OpenSCAD like the
"Install OpenSCAD" button and prints the program's path."""
import asyncio
import sys
from pathlib import Path

from .engine import Engine


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "install":
        print(__doc__)
        return 2
    eng = Engine(Path(argv[1]))
    asyncio.run(eng.install())
    inst = eng.find(fresh=True)
    print(inst.exe)
    print("version", inst.version, "flags", " ".join(eng.flags(inst)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
