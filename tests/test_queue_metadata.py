from app.queue.metadata import parse_duration, parse_file
from app.queue.schedule import Schedule
from tests.queue_samples import PNG, bambu_3mf, bambu_gcode, cura_gcode, prusa_gcode


def write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_durations():
    assert parse_duration("1d 2h 3m 4s") == 93784
    assert parse_duration("6342") == 6342
    assert parse_duration(" 45m 0s") == 2700
    assert parse_duration("soon") is None


def test_bambu_gcode(tmp_path):
    m = parse_file(write(tmp_path, "a.gcode", bambu_gcode()), "a.gcode")
    p = m.plates[0]
    assert m.sliced and m.slicer == "BambuStudio" and m.printer_model == "P1S"
    assert p.est_time_s == 4458 and p.filament_g == 11.5
    assert p.filaments[0].type == "PLA" and p.filaments[0].color == "#FF0000"
    assert p.thumbnail == PNG
    assert m.layer_height == 0.2 and m.nozzle == 0.4


def test_prusa_gcode_multi_material(tmp_path):
    m = parse_file(write(tmp_path, "b.gcode", prusa_gcode()), "b.gcode")
    p = m.plates[0]
    assert m.slicer == "PrusaSlicer" and m.printer_model == "MK4S"
    assert p.est_time_s == 93784 and abs(p.filament_g - 30.25) < 0.1
    assert [f.type for f in p.filaments] == ["PETG"]  # the unused second extruder is skipped


def test_cura_gcode(tmp_path):
    m = parse_file(write(tmp_path, "c.gcode", cura_gcode()), "c.gcode")
    p = m.plates[0]
    assert m.slicer == "Cura" and m.printer_model == "Ender-3"
    assert p.est_time_s == 6342 and 9 < p.filament_g < 11


def test_bambu_3mf_plates(tmp_path):
    m = parse_file(write(tmp_path, "d.gcode.3mf", bambu_3mf()), "d.gcode.3mf")
    assert m.sliced and m.printer_model == "P1S" and m.nozzle == 0.4
    assert [p.index for p in m.plates] == [1, 2]
    assert m.plates[1].est_time_s == 7200 and m.plates[1].filament_g == 20.0
    assert [(f.type, f.color, f.slot) for f in m.plates[0].filaments] == [("PLA", "#FFFFFF", 1), ("PETG", "#000000", 3)]
    assert m.plates[0].thumbnail == PNG


def test_unsliced_3mf(tmp_path):
    m = parse_file(write(tmp_path, "e.3mf", bambu_3mf(sliced=False)), "e.3mf")
    assert not m.sliced and m.plates == [] and m.thumbnail == PNG


def test_bad_files(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        parse_file(write(tmp_path, "x.3mf", b"not a zip"), "x.3mf")
    with pytest.raises(ValueError):
        parse_file(write(tmp_path, "x.stl", b"solid"), "x.stl")


# ---- schedule -------------------------------------------------------------
from datetime import datetime  # noqa: E402


def ts(day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm).timestamp()  # 2026-12-07 is a Monday


def test_continuous_schedule():
    s = Schedule(mode="continuous", awake_from="07:00", awake_to="23:00")
    assert s.next_available(ts(7, 12)) == ts(7, 12)
    assert s.next_available(ts(7, 23, 30)) == ts(8, 7)
    assert s.next_available(ts(8, 3)) == ts(8, 7)


def test_night_owl_schedule_wraps_midnight():
    s = Schedule(mode="continuous", awake_from="10:00", awake_to="02:00")
    assert s.next_available(ts(7, 1)) == ts(7, 1)
    assert s.next_available(ts(7, 3)) == ts(7, 10)


def test_rounds_schedule_with_weekdays():
    s = Schedule.from_dict({"mode": "rounds", "rounds": [
        {"time": "7:30", "days": [0, 1, 2, 3, 4]}, {"time": "16:30", "days": [0, 1, 2, 3, 4, 5, 6]}, {"time": "10:00", "days": [5, 6]}]})
    assert [r["time"] for r in s.rounds] == ["07:30", "10:00", "16:30"]
    assert s.next_available(ts(7, 8)) == ts(7, 16, 30)          # Monday
    assert s.next_available(ts(7, 17)) == ts(8, 7, 30)
    assert s.next_available(ts(12, 17)) == ts(13, 10)           # Saturday evening -> Sunday 10:00
    assert len(s.round_times(ts(7, 0), ts(13, 23))) == 5 + 7 + 2


def test_bad_schedule():
    import pytest
    with pytest.raises(ValueError):
        Schedule.from_dict({"mode": "rounds", "rounds": []})
    with pytest.raises(ValueError):
        Schedule.from_dict({"awake_from": "25:00"})
