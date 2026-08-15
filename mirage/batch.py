# mirage/batch.py
from __future__ import annotations

import uuid
from dataclasses import dataclass

from mirage.noise import ImuSample, PoseSample


@dataclass(frozen=True)
class Batch:
    stream: str
    batch_id: str
    records: list[dict]
    t_min: float
    t_max: float


def _chunks(samples: list, batch_size: int) -> list[list]:
    return [samples[i : i + batch_size] for i in range(0, len(samples), batch_size)]


def build_pose_batches(samples: list[PoseSample], batch_size: int = 50) -> list[Batch]:
    batches = []
    for chunk in _chunks(samples, batch_size):
        records = [
            {
                "seq": seq,
                "t": s.t,
                "x": s.x,
                "y": s.y,
                "z": s.z,
                "qw": s.qw,
                "qx": s.qx,
                "qy": s.qy,
                "qz": s.qz,
            }
            for seq, s in enumerate(chunk)
        ]
        batches.append(
            Batch(
                stream="poses",
                batch_id=str(uuid.uuid4()),
                records=records,
                t_min=chunk[0].t,
                t_max=chunk[-1].t,
            )
        )
    return batches


def build_imu_batches(samples: list[ImuSample], batch_size: int = 50) -> list[Batch]:
    batches = []
    for chunk in _chunks(samples, batch_size):
        records = [
            {
                "seq": seq,
                "t": s.t,
                "ax": s.ax,
                "ay": s.ay,
                "az": s.az,
                "gx": s.gx,
                "gy": s.gy,
                "gz": s.gz,
            }
            for seq, s in enumerate(chunk)
        ]
        batches.append(
            Batch(
                stream="imu",
                batch_id=str(uuid.uuid4()),
                records=records,
                t_min=chunk[0].t,
                t_max=chunk[-1].t,
            )
        )
    return batches
