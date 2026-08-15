# tests/test_batch.py
import uuid

from mirage.batch import build_imu_batches, build_pose_batches
from mirage.noise import ImuSample, PoseSample


def _pose(t: float) -> PoseSample:
    return PoseSample(t=t, x=1.0, y=2.0, z=3.0, qw=1.0, qx=0.0, qy=0.0, qz=0.0)


def _imu(t: float) -> ImuSample:
    return ImuSample(t=t, ax=0.1, ay=0.2, az=0.3, gx=0.0, gy=0.0, gz=0.01)


def test_build_pose_batches_splits_by_batch_size():
    samples = [_pose(float(i)) for i in range(5)]
    batches = build_pose_batches(samples, batch_size=2)
    assert len(batches) == 3
    assert [len(b.records) for b in batches] == [2, 2, 1]


def test_build_pose_batches_record_fields_match_balise_schema():
    samples = [_pose(0.5)]
    batches = build_pose_batches(samples, batch_size=10)
    record = batches[0].records[0]
    assert record.keys() == {"seq", "t", "x", "y", "z", "qw", "qx", "qy", "qz"}
    assert record["seq"] == 0
    assert record["t"] == 0.5
    assert record["x"] == 1.0


def test_build_pose_batches_seq_is_zero_indexed_per_batch():
    samples = [_pose(float(i)) for i in range(4)]
    batches = build_pose_batches(samples, batch_size=2)
    assert [r["seq"] for r in batches[0].records] == [0, 1]
    assert [r["seq"] for r in batches[1].records] == [0, 1]


def test_build_pose_batches_sets_stream_and_t_range():
    samples = [_pose(float(i)) for i in range(3)]
    batches = build_pose_batches(samples, batch_size=10)
    assert batches[0].stream == "poses"
    assert batches[0].t_min == 0.0
    assert batches[0].t_max == 2.0


def test_build_pose_batches_assigns_unique_batch_ids():
    samples = [_pose(float(i)) for i in range(4)]
    batches = build_pose_batches(samples, batch_size=2)
    ids = {b.batch_id for b in batches}
    assert len(ids) == 2
    for batch_id in ids:
        uuid.UUID(batch_id)  # does not raise


def test_build_imu_batches_record_fields_match_balise_schema():
    samples = [_imu(0.5)]
    batches = build_imu_batches(samples, batch_size=10)
    record = batches[0].records[0]
    assert record.keys() == {"seq", "t", "ax", "ay", "az", "gx", "gy", "gz"}
    assert batches[0].stream == "imu"
