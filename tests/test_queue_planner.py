from datetime import datetime

from app.queue import planner
from app.queue.schedule import Schedule
from app.queue.service import ams_mapping


def ts(day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm).timestamp()


def item(iid, hours, priority=0, remaining=1, **kw):
    return {"id": iid, "name": f"job{iid}", "est_time_s": int(hours * 3600), "priority": priority,
            "remaining": remaining, "held": False, **kw}


ok = lambda p, it: (True, None)  # noqa: E731
DAY = Schedule(mode="continuous", awake_from="07:00", awake_to="23:00")


def test_queue_order_during_the_day():
    items = [item(1, 1), item(2, 9), item(3, 3)]
    assert planner.pick({}, items, ts(7, 10), DAY, ok)["id"] == 1


def test_long_job_before_the_night():
    # At 22:00 a 1 h job would sit finished until 07:00; the 9 h job finishes as you wake up.
    items = [item(1, 1), item(2, 9)]
    assert planner.pick({}, items, ts(7, 22), DAY, ok)["id"] == 2


def test_priority_wins_over_fit():
    items = [item(1, 9), item(2, 1, priority=1)]
    assert planner.pick({}, items, ts(7, 22), DAY, ok)["id"] == 2


def test_held_and_unfit_are_skipped():
    items = [item(1, 1, held=True), item(2, 1, ext=".gcode"), item(3, 1)]
    fits = lambda p, it: (it.get("ext") != ".gcode", None)  # noqa: E731
    assert planner.pick({}, items, ts(7, 10), DAY, fits)["id"] == 3
    assert planner.pick({}, [item(1, 1, held=True)], ts(7, 10), DAY, ok) is None


def test_rounds_prefer_job_that_finishes_before_next_round():
    s = Schedule.from_dict({"mode": "rounds", "rounds": [{"time": "08:00"}, {"time": "12:00"}, {"time": "17:00"}]})
    # At 12:00 the next round is 17:00: a 4.5 h job waits 30 min, a 6 h job waits until 08:00 tomorrow.
    items = [item(1, 6), item(2, 4.5)]
    assert planner.pick({}, items, ts(7, 12), s, ok)["id"] == 2


def test_simulate_plan_rounds():
    s = Schedule.from_dict({"mode": "rounds", "rounds": [{"time": "08:00"}, {"time": "12:00"}, {"time": "17:00"}]})
    now = ts(7, 12)
    printers = [
        {"id": 1, "plan_state": "free"},
        {"id": 2, "plan_state": "busy", "free_at": now + 3600, "job_name": "x"},
        {"id": 3, "plan_state": "plate", "job_name": "y"},
        {"id": 4, "plan_state": "off", "plan_reason": "Offline"},
    ]
    items = [item(1, 4, remaining=5)]
    plan = planner.simulate(now, printers, items, s, ok, horizon_s=30 * 3600)
    starts = sorted((a["printer_id"], a["start"]) for a in plan.assignments)
    # printer 1 now, printers 2 and 3 at the 17:00 round, printer 1 again at 17:00, one more at 08:00
    assert (1, now) in starts and (2, ts(7, 17)) in starts and (3, ts(7, 17)) in starts
    assert len(starts) == 5
    assert plan.eta[1] is not None
    assert plan.unplanned == [{"printer_id": 4, "reason": "Offline"}]
    assert any(c["printer_id"] == 3 and c["at"] == ts(7, 17) for c in plan.clears)


def test_eta_none_when_nothing_can_print():
    plan = planner.simulate(ts(7, 10), [{"id": 1, "plan_state": "free"}], [item(1, 1)], DAY, lambda p, it: (False, "x"))
    assert plan.eta[1] is None and plan.assignments == []


def test_ams_mapping_matches_type_and_colour():
    ams = [{"unit": 0, "slot": 0, "type": "PLA", "color": "#000000"},
           {"unit": 0, "slot": 1, "type": "PLA", "color": "#FFFFFF"},
           {"unit": 1, "slot": 2, "type": "PETG-HF", "color": "#101010"}]
    fil = [{"slot": 1, "type": "PLA", "color": "#FAFAFA"}, {"slot": 3, "type": "PETG", "color": "#000000"}]
    assert ams_mapping(ams, fil) == [1, -1, 6]
    assert ams_mapping(ams, [{"slot": 1, "type": "TPU", "color": ""}]) is None
