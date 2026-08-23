import pytest

from mirage.batch import Batch
from mirage.delivery import FaultSchedule, plan_delivery
from mirage.faults import ALL_FAULT_TYPES, FaultEvent
from mirage.scenario import load_scenario


def _batch(i: int) -> Batch:
    return Batch(stream="poses", batch_id=f"b{i}", records=[], t_min=float(i), t_max=float(i) + 0.9)


def _ids(actions):
    return [a.batch.batch_id for a in actions]


def test_late_delivery_is_a_known_fault_type():
    assert "late_delivery" in ALL_FAULT_TYPES


def test_late_batch_is_deferred_to_the_end_of_its_stream():
    batches = [_batch(i) for i in range(4)]
    schedule = FaultSchedule([FaultEvent(t=1.0, type="late_delivery")])
    assert _ids(plan_delivery(batches, schedule)) == ["b0", "b2", "b3", "b1"]


def test_unaffected_batches_keep_their_relative_order():
    batches = [_batch(i) for i in range(5)]
    schedule = FaultSchedule([FaultEvent(t=2.0, type="late_delivery")])
    assert _ids(plan_delivery(batches, schedule)) == ["b0", "b1", "b3", "b4", "b2"]


def test_multiple_late_batches_keep_their_relative_order_at_the_end():
    batches = [_batch(i) for i in range(5)]
    schedule = FaultSchedule(
        [FaultEvent(t=1.0, type="late_delivery"), FaultEvent(t=3.0, type="late_delivery")]
    )
    assert _ids(plan_delivery(batches, schedule)) == ["b0", "b2", "b4", "b1", "b3"]


def test_last_batch_marked_late_leaves_order_unchanged():
    batches = [_batch(i) for i in range(3)]
    schedule = FaultSchedule([FaultEvent(t=2.0, type="late_delivery")])
    assert _ids(plan_delivery(batches, schedule)) == ["b0", "b1", "b2"]


def test_late_batch_is_flagged_on_its_action():
    batches = [_batch(i) for i in range(3)]
    schedule = FaultSchedule([FaultEvent(t=1.0, type="late_delivery")])
    actions = plan_delivery(batches, schedule)
    assert [a.late for a in actions] == [False, False, True]


def test_no_late_fault_leaves_order_untouched():
    batches = [_batch(i) for i in range(4)]
    assert _ids(plan_delivery(batches, FaultSchedule([]))) == ["b0", "b1", "b2", "b3"]


def test_scenario_parses_late_delivery(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(
        "name: late\nduration_s: 3\ntrajectory: {type: straight_line, speed_mps: 1}\n"
        "sensors: {pose_hz: 10, imu_hz: 10}\n"
        "faults:\n  - t: 1.0\n    type: late_delivery\n"
    )
    assert load_scenario(str(path)).faults[0].type == "late_delivery"
