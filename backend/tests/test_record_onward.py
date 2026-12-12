"""The record plan: one step, a whole timeline, or from the failure to the end."""
import server

STEPS = [{"id": f"st_{i}"} for i in range(6)]


def test_single_step_rerecord_stops_after_that_step():
    steps, capture = server.record_plan(STEPS, 2)
    assert [s["id"] for s in steps] == ["st_0", "st_1", "st_2"]
    assert capture == {2}


def test_onward_keeps_every_later_step():
    steps, capture = server.record_plan(STEPS, 2, onward=True)
    assert len(steps) == 6
    assert capture == {2, 3, 4, 5}


def test_onward_from_the_last_step_captures_only_it():
    steps, capture = server.record_plan(STEPS, 5, onward=True)
    assert len(steps) == 6
    assert capture == {5}


def test_full_record_captures_everything():
    steps, capture = server.record_plan(STEPS, None)
    assert len(steps) == 6
    assert capture is None


def test_explicit_indexes_win_over_onward():
    steps, capture = server.record_plan(STEPS, None, [1, 4], onward=True)
    assert len(steps) == 6
    assert capture == {1, 4}
