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
            f_end = f.t + f.duration_s
            if batch.t_max >= f.t and batch.t_min < f_end:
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
    # compute swaps from the original list, not while mutating actions,
    # so one fault can't cascade into repeated swaps of the same batch
    swap_indices = [
        i
        for i, b in enumerate(batches)
        if schedule.out_of_order_at(b) and i + 1 < len(batches)
    ]
    swapped: set[int] = set()
    for i in swap_indices:
        if i in swapped or i + 1 in swapped:
            continue
        actions[i], actions[i + 1] = actions[i + 1], actions[i]
        swapped.update({i, i + 1})
    # deferral is ordinal, not wall-clock: the engine sends as fast as the
    # network allows, so "late" means "arrives after every batch generated
    # after it"
    return [a for a in actions if not a.late] + [a for a in actions if a.late]
