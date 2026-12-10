# Vendored: Gridfinity Rebuilt in OpenSCAD

`gridfinity-rebuilt/` is an unchanged copy of the bins and baseplate generators from
https://github.com/kennetek/gridfinity-rebuilt-openscad, commit `910e22d8607fd7f5f51ad5e5cbc5287a76810bfd`
(2025-08-31). MIT License (see `gridfinity-rebuilt/LICENSE`). `src/external/threads-scad` is by Ryan A. Colyer, CC0.

Only `gridfinity-rebuilt-bins.scad`, `gridfinity-rebuilt-baseplate.scad`, `src/` and `LICENSE` are copied.
Spoolmill never edits these files: it runs them with OpenSCAD and sets the customizer variables with `-D`
(see `app/gridfinity/params.py`). To update, copy the same files from a newer commit, change the commit above and
run `python -m pytest tests/test_gridfinity.py` (the live test needs OpenSCAD, see `tests.yml`).
