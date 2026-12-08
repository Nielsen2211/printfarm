from app.adapters.bambu import _deep_merge, parse_report
from app.adapters.moonraker import parse_status
from app.adapters.octoprint import parse
from app.models import Status


def test_bambu_printing():
    st = parse_report({"gcode_state": "RUNNING", "mc_percent": 42, "mc_remaining_time": 75, "subtask_name": "Krog",
                       "layer_num": 10, "total_layer_num": 100, "nozzle_temper": 219.5, "bed_temper": 55})
    assert st.status == Status.PRINTING
    assert st.progress == 42 and st.remaining_s == 75 * 60
    assert st.job_name == "Krog" and st.layer == 10


def test_bambu_finish_and_error():
    assert parse_report({"gcode_state": "FINISH"}).status == Status.FINISHED
    assert parse_report({"gcode_state": "FINISH"}).remaining_s is None
    st = parse_report({"gcode_state": "IDLE", "print_error": 0x03004006})  # nozzle clogged
    assert st.status == Status.ERROR and st.error == "Nozzle clogged or filament stuck"
    assert st.alerts[0]["code"] == "0300_4006" and st.alerts[0]["da"]["title"].startswith("Dysen")
    st = parse_report({"gcode_state": "IDLE", "print_error": 50348044})  # 0300_400C: the last print was cancelled
    assert st.status == Status.IDLE and st.error is None and st.alerts[0]["harmless"]
    assert parse_report({"gcode_state": "PAUSE", "print_error": 1}).status == Status.PAUSED


def test_bambu_ams_and_partial_merge():
    raw = {}
    _deep_merge(raw, {"gcode_state": "RUNNING", "mc_percent": 5, "ams": {"ams": [
        {"id": "0", "tray": [{"id": "0", "tray_type": "PLA", "tray_color": "FF0000FF", "remain": 80,
                              "tray_sub_brands": "PLA Basic"}, {"id": "1"}]}]}})
    _deep_merge(raw, {"mc_percent": 6})  # P1/A1 send only what changed
    st = parse_report(raw)
    assert st.progress == 6 and st.status == Status.PRINTING
    assert st.extra["ams"] == [{"unit": 0, "slot": 0, "type": "PLA", "name": "PLA Basic", "color": "#FF0000",
                                 "remain": 80}]


def test_moonraker():
    st = parse_status({"webhooks": {"state": "ready"},
                       "print_stats": {"state": "printing", "filename": "sub/benchy.gcode", "print_duration": 600,
                                       "info": {"current_layer": 3, "total_layer": 30}},
                       "display_status": {"progress": 0.25}, "extruder": {"temperature": 210, "target": 210}})
    assert st.status == Status.PRINTING and st.progress == 25.0
    assert st.remaining_s == 1800 and st.job_name == "benchy"
    assert parse_status({"webhooks": {"state": "shutdown", "state_message": "MCU"}}).status == Status.ERROR
    assert parse_status({"print_stats": {"state": "complete"}}).status == Status.FINISHED


def test_octoprint():
    job = {"state": "Printing", "job": {"file": {"name": "a.gcode"}}, "progress": {"completion": 50.0, "printTimeLeft": 900}}
    st = parse(job, {"temperature": {"tool0": {"actual": 200, "target": 205}}})
    assert st.status == Status.PRINTING and st.remaining_s == 900 and st.nozzle_target == 205
    done = {"state": "Operational", "job": {"file": {"name": "a.gcode"}}, "progress": {"completion": 100.0}}
    assert parse(done, None).status == Status.FINISHED
    assert parse({"state": "Offline"}, None).status == Status.OFFLINE
    assert parse({"state": "Offline after error"}, None).status == Status.ERROR
