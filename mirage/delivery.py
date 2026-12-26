# mirage/delivery.py
from __future__ import annotations

from dataclasses import dataclass

from mirage.batch import Batch
from mirage.faults import FaultEvent


@dataclass
class DeliveryAction:
    batch: Batch
    simulate_failure_once: bool = False
    duplicate: bool = False
    late: bool = False


class FaultSchedule:
    def __init__(self, faults: list[FaultEvent]):
        self.faults = faults

    def network_drop_active(self, batch: Batch) -> bool:
        # half-open [f.t, f_end), matching sensor_dropout's convention
        for f in self.faults:
            if f.type != "network_drop":
                continue
            if batch.t_max >= f.t and batch.t_min < f.end_t:
                return True
        return False

    def duplicate_at(self, batch: Batch) -> bool:
        return any(
            f.type == "duplicate_batch" and batch.t_min <= f.t <= batch.t_max
            for f in self.faults
        )

    def out_of_order_at(self, batch: Batch) -> bool:
        return any(
            f.type == "out_of_order" and batch.t_min <= f.t <= batch.t_max
            for f in self.faults
        )

    def late_delivery_at(self, batch: Batch) -> bool:
        return any(
            f.type == "late_delivery" and batch.t_min <= f.t <= batch.t_max
            for f in self.faults
        )


def _swap_indices(batches: list[Batch], schedule: FaultSchedule) -> list[int]:
    """Indices of batches that trade places with their successor. A batch moves
    at most once, so adjacent faults cannot cascade."""
    indices: list[int] = []
    for i, batch in enumerate(batches[:-1]):
        if schedule.out_of_order_at(batch) and (not indices or i > indices[-1] + 1):
            indices.append(i)
    return indices


def plan_delivery(batches: list[Batch], schedule: FaultSchedule) -> list[DeliveryAction]:
    actions = [
        DeliveryAction(
            batch=b,
            simulate_failure_once=schedule.network_drop_active(b),
            duplicate=schedule.duplicate_at(b),
            late=schedule.late_delivery_at(b),
        )
        for b in batches
    ]
    for i in _swap_indices(batches, schedule):
        actions[i], actions[i + 1] = actions[i + 1], actions[i]
    # deferral is ordinal, not wall-clock: the engine sends as fast as the
    # network allows, so "late" means "arrives after every batch generated
    # after it"
    return [a for a in actions if not a.late] + [a for a in actions if a.late]


def triggered_faults(
    faults: list[FaultEvent], streams: list[list[Batch]], triggered_dropouts: set[int]
) -> dict[str, int]:
    """How many faults of each type actually fired — a different number from
    how many the scenario configures (one scheduled past `duration_s` never
    intersects any data)."""
    counts: dict[str, int] = {}
    batches = [b for stream in streams for b in stream]
    schedule = FaultSchedule(faults)
    swapped = [stream[i] for stream in streams for i in _swap_indices(stream, schedule)]
    for i, fault in enumerate(faults):
        one = FaultSchedule([fault])
        if fault.type == "sensor_dropout":
            fired = i in triggered_dropouts
        elif fault.type == "noise_spike":
            fired = fault.magnitude > 0 and any(
                fault.active_at(record["t"]) for b in batches for record in b.records
            )
        elif fault.type == "network_drop":
            fired = any(one.network_drop_active(b) for b in batches)
        elif fault.type == "duplicate_batch":
            fired = any(one.duplicate_at(b) for b in batches)
        elif fault.type == "out_of_order":
            fired = any(one.out_of_order_at(b) for b in swapped)
        else:
            fired = any(one.late_delivery_at(b) for b in batches)
        if fired:
            counts[fault.type] = counts.get(fault.type, 0) + 1
    return counts
