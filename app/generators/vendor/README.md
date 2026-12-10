# Vendored OpenSCAD models for the generators

Spoolmill runs these files with OpenSCAD and sets their variables with `-D` (see `app/generators/catalog.py`).
They are unchanged copies unless noted, so they can be updated by copying a newer version over them.
After an update run `python -m pytest tests/test_generators.py` (the live test needs OpenSCAD, see `tests.yml`).

| Folder | What | From | Licence |
|---|---|---|---|
| `spoolmill/label.scad` | labels, name plates, Gridfinity and spool labels | written for Spoolmill | AGPL-3.0-only, like Spoolmill |
| `swatch/swatch.scad` | filament swatch | "Customizable Filament Swatch", Version ZA (January 2022) by MC Geisler (Makkuro), https://www.printables.com/model/27814-filament-swatch, copied from the template in https://github.com/mjonuschat/swatchify (`templates/swatch.scad`, branch `master`, 2026-12-10) | CC BY 4.0, see `swatch/LICENSE.md` |
| `autotowers/temptower.scad`, `retracttower.scad`, `flowtower.scad` | calibration towers | AutoTowersGenerator by Brad Kartchner, https://github.com/kartchnb/AutoTowersPlugin (`Resources/OpenScad/`, branch `main`, 2026-12-10) | AGPL-3.0, see `autotowers/LICENSE.md` |

Text uses "Liberation Sans:style=Bold", which comes with OpenSCAD (the originals ask for fonts such as Arial or Aldo,
which a Raspberry Pi doesn't have). The towers' per-section temperature, flow and retraction are not in the models:
the AutoTowers plugin does that in Cura, Spoolmill does it after slicing (`app/generators/tune.py`).
