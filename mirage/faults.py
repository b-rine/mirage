# mirage/faults.py
from __future__ import annotations

from dataclasses import dataclass

DATA_FAULT_TYPES = {"sensor_dropout", "noise_spike"}
DELIVERY_FAULT_TYPES = {"network_drop", "duplicate_batch", "out_of_order", "late_delivery"}
ALL_FAULT_TYPES = DATA_FAULT_TYPES | DELIVERY_FAULT_TYPES

# types whose effect spans a time window and so need a positive duration_s;
# the rest fire at a single instant t
WINDOWED_FAULT_TYPES = {"network_drop", "sensor_dropout", "noise_spike"}

# types that need a magnitude; for the rest it is meaningless and ignored
MAGNITUDE_FAULT_TYPES = {"noise_spike"}


@dataclass(frozen=True)
class FaultEvent:
    t: float
    type: str
    duration_s: float = 0.0
    magnitude: float = 0.0

    def active_at(self, t: float) -> bool:
        return self.t <= t < self.t + self.duration_s

    def __post_init__(self) -> None:
        if self.type not in ALL_FAULT_TYPES:
            raise ValueError(
                f"Unknown fault type '{self.type}'; expected one of {sorted(ALL_FAULT_TYPES)}"
            )


def apply_sensor_dropout(samples: list, faults: list[FaultEvent]) -> list:
    dropout_faults = [f for f in faults if f.type == "sensor_dropout"]
    if not dropout_faults:
        return list(samples)

    result = []
    window_counts: dict[int, int] = {}
    for sample in samples:
        active_fault = next(
            (
                f
                for f in dropout_faults
                if f.t <= sample.t < f.t + f.duration_s
            ),
            None,
        )
        if active_fault is None:
            result.append(sample)
            continue
        key = id(active_fault)
        count = window_counts.get(key, 0)
        window_counts[key] = count + 1
        if count % 2 == 0:
            result.append(sample)
    return result


def extra_noise_std(faults: list[FaultEvent], t: float) -> float:
    """Standard deviation `noise_spike` faults add on top of the scenario's own.

    Additive rather than multiplicative: a scenario is free to configure a zero
    base std, and any multiple of zero is zero.
    """
    return sum(f.magnitude for f in faults if f.type == "noise_spike" and f.active_at(t))
