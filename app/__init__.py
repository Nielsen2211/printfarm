__version__ = "0.5.4.1"

import os as _os


def _legacy_env() -> None:
    """Spoolmill was called PrintFarm before. Settings from then (PRINTFARM_PORT ...) still work: each one fills in
    the SPOOLMILL_ setting of the same name, unless that is set too."""
    old = "PRINT" + "FARM_"   # legacy-name (spelled in two parts so the rename leaves it alone)
    for key, value in list(_os.environ.items()):
        if key.startswith(old):
            _os.environ.setdefault("SPOOLMILL_" + key[len(old):], value)


_legacy_env()
