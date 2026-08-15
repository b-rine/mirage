# tests/test_faults.py
import pytest

from mirage.faults import FaultEvent, apply_sensor_dropout
from mirage.noise import PoseSample


def _sample(t: float) -> PoseSample:
    return PoseSample(t=t, x=0.0, y=0.0, z=0.0, qw=1.0, qx=0.0, qy=0.0, qz=0.0)


def test_fault_event_rejects_unknown_type():
    with pytest.raises(ValueError):
        FaultEvent(t=1.0, type="not_a_real_fault")


def test_fault_event_accepts_known_types():
    for fault_type in ("network_drop", "duplicate_batch", "out_of_order", "sensor_dropout"):
        FaultEvent(t=0.0, type=fault_type, duration_s=1.0)


def test_apply_sensor_dropout_drops_every_other_sample_in_window():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)]
    fault = FaultEvent(t=1.0, type="sensor_dropout", duration_s=4.0)  # covers t in [1,5)
    result = apply_sensor_dropout(samples, [fault])
    # t=1,2,3,4 are in-window (4 samples): keep index 0 (t=1), drop index 1 (t=2),
    # keep index 2 (t=3), drop index 3 (t=4). t=0,5,6 are outside the window, kept.
    result_ts = [s.t for s in result]
    assert result_ts == [0.0, 1.0, 3.0, 5.0, 6.0]


def test_apply_sensor_dropout_no_faults_returns_samples_unchanged():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0)]
    result = apply_sensor_dropout(samples, [])
    assert result == samples


def test_apply_sensor_dropout_ignores_delivery_fault_types():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0, 3.0)]
    fault = FaultEvent(t=0.0, type="network_drop", duration_s=10.0)
    result = apply_sensor_dropout(samples, [fault])
    assert result == samples
