# tests/test_delivery.py
from mirage.batch import Batch
from mirage.delivery import FaultSchedule, plan_delivery
from mirage.faults import FaultEvent


def _batch(t_min: float, t_max: float, batch_id: str = "b") -> Batch:
    return Batch(stream="poses", batch_id=batch_id, records=[], t_min=t_min, t_max=t_max)


def test_network_drop_active_when_fault_window_overlaps_batch():
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=3.0)])
    assert schedule.network_drop_active(_batch(6.0, 7.0)) is True
    assert schedule.network_drop_active(_batch(0.0, 1.0)) is False


def test_network_drop_active_at_exact_boundary_overlap():
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=3.0)])
    # fault window is [5, 8]; a batch spanning [4, 5] touches the start.
    assert schedule.network_drop_active(_batch(4.0, 5.0)) is True


def test_duplicate_at_when_fault_time_falls_in_batch_range():
    schedule = FaultSchedule([FaultEvent(t=2.5, type="duplicate_batch")])
    assert schedule.duplicate_at(_batch(2.0, 3.0)) is True
    assert schedule.duplicate_at(_batch(4.0, 5.0)) is False


def test_out_of_order_at_when_fault_time_falls_in_batch_range():
    schedule = FaultSchedule([FaultEvent(t=1.5, type="out_of_order")])
    assert schedule.out_of_order_at(_batch(1.0, 2.0)) is True
    assert schedule.out_of_order_at(_batch(3.0, 4.0)) is False


def test_plan_delivery_with_no_faults_returns_one_action_per_batch_in_order():
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b")]
    actions = plan_delivery(batches, FaultSchedule([]))
    assert [a.batch.batch_id for a in actions] == ["a", "b"]
    assert all(not a.simulate_failure_once and not a.duplicate for a in actions)


def test_plan_delivery_marks_network_drop_batch_for_simulated_failure():
    batches = [_batch(0.0, 1.0, "a"), _batch(5.0, 6.0, "b")]
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=2.0)])
    actions = plan_delivery(batches, schedule)
    by_id = {a.batch.batch_id: a for a in actions}
    assert by_id["a"].simulate_failure_once is False
    assert by_id["b"].simulate_failure_once is True


def test_plan_delivery_marks_duplicate_batch():
    batches = [_batch(0.0, 1.0, "a")]
    schedule = FaultSchedule([FaultEvent(t=0.5, type="duplicate_batch")])
    actions = plan_delivery(batches, schedule)
    assert actions[0].duplicate is True


def test_plan_delivery_swaps_order_for_out_of_order_fault():
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b"), _batch(2.0, 3.0, "c")]
    schedule = FaultSchedule([FaultEvent(t=0.5, type="out_of_order")])
    actions = plan_delivery(batches, schedule)
    assert [a.batch.batch_id for a in actions] == ["b", "a", "c"]


def test_plan_delivery_adjacent_out_of_order_faults_do_not_cascade():
    # Fault at t=0.5 claims batch "a" (index 0); fault at t=1.5 claims batch
    # "b" (index 1) — both faults want to swap through "b", but a batch may
    # only participate in one swap, so the second claim is dropped rather
    # than cascading into a multi-position shuffle.
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b"), _batch(2.0, 3.0, "c")]
    schedule = FaultSchedule(
        [
            FaultEvent(t=0.5, type="out_of_order"),
            FaultEvent(t=1.5, type="out_of_order"),
        ]
    )
    actions = plan_delivery(batches, schedule)
    assert [a.batch.batch_id for a in actions] == ["b", "a", "c"]
