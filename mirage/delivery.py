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


class FaultSchedule:
    def __init__(self, faults: list[FaultEvent]):
        self.faults = faults

    def network_drop_active(self, batch: Batch) -> bool:
        # Half-open fault window [f.t, f_end), consistent with sensor_dropout's
        # convention (Task 3) rather than an inclusive-both-ends window.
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


def plan_delivery(batches: list[Batch], schedule: FaultSchedule) -> list[DeliveryAction]:
    actions = [
        DeliveryAction(
            batch=b,
            simulate_failure_once=schedule.network_drop_active(b),
            duplicate=schedule.duplicate_at(b),
        )
        for b in batches
    ]
    # Decide which positions swap *before* mutating anything: computing this
    # from the original `batches` list (rather than iterating `actions` while
    # swapping it in place) avoids a single fault cascading into repeated
    # swaps of the same element. `swapped` additionally guards against two
    # *adjacent* out_of_order faults both claiming the same batch — each
    # batch participates in at most one swap, so adjacent faults never
    # cascade into a multi-position shuffle.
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
    return actions
