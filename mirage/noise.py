# mirage/noise.py
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from mirage.trajectories import Trajectory


@dataclass(frozen=True)
class PoseSample:
    t: float
    x: float
    y: float
    z: float
    qw: float
    qx: float
    qy: float
    qz: float


@dataclass(frozen=True)
class ImuSample:
    t: float
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float


def _time_steps(duration_s: float, hz: float) -> list[float]:
    dt = 1.0 / hz
    # int(duration_s * hz), not round(duration_s / dt): rounding can emit a
    # sample past duration_s for non-exact durations (e.g. duration_s=1.06,
    # hz=10 would round up to a spurious t=1.1 sample). This also matches the
    # expected-count formula the integration tests use (Task 9).
    n = int(duration_s * hz) + 1
    return [i * dt for i in range(n)]


def generate_pose_samples(
    trajectory: Trajectory,
    duration_s: float,
    pose_hz: float,
    pose_std_m: float,
    rng: random.Random,
) -> list[PoseSample]:
    samples = []
    for t in _time_steps(duration_s, pose_hz):
        pose = trajectory.pose_at(t)
        samples.append(
            PoseSample(
                t=t,
                x=pose.x + rng.gauss(0.0, pose_std_m),
                y=pose.y + rng.gauss(0.0, pose_std_m),
                z=pose.z + rng.gauss(0.0, pose_std_m),
                qw=pose.qw,
                qx=pose.qx,
                qy=pose.qy,
                qz=pose.qz,
            )
        )
    return samples


def _yaw(pose) -> float:
    return 2 * math.atan2(pose.qz, pose.qw)


def _wrapped_angle_diff(a: float, b: float) -> float:
    """Shortest signed angular difference a - b, wrapped to [-pi, pi].

    Subtracting raw wrapped yaw values breaks down whenever heading crosses
    the +-pi boundary (e.g. every loop trajectory does) -- the raw difference
    jumps by ~2*pi even though the true angular rate is small and continuous.
    """
    return math.atan2(math.sin(a - b), math.cos(a - b))


def generate_imu_samples(
    trajectory: Trajectory,
    duration_s: float,
    imu_hz: float,
    accel_std: float,
    gyro_std: float,
    rng: random.Random,
) -> list[ImuSample]:
    eps = 1e-3
    samples = []
    for t in _time_steps(duration_s, imu_hz):
        if t - eps < 0.0:
            # Forward second difference at the lower boundary: centering the
            # stencil at t=0 would clamp t_prev to t itself (a zero-width
            # interval), producing a spurious huge acceleration on the very
            # first sample instead of the true near-zero value.
            p0 = trajectory.pose_at(t)
            p1 = trajectory.pose_at(t + eps)
            p2 = trajectory.pose_at(t + 2 * eps)
            ax = (p0.x - 2 * p1.x + p2.x) / (eps**2)
            ay = (p0.y - 2 * p1.y + p2.y) / (eps**2)
            az = (p0.z - 2 * p1.z + p2.z) / (eps**2)
            gz = _wrapped_angle_diff(_yaw(p1), _yaw(p0)) / eps
        else:
            p_prev = trajectory.pose_at(t - eps)
            p_curr = trajectory.pose_at(t)
            p_next = trajectory.pose_at(t + eps)

            ax = (p_next.x - 2 * p_curr.x + p_prev.x) / (eps**2)
            ay = (p_next.y - 2 * p_curr.y + p_prev.y) / (eps**2)
            az = (p_next.z - 2 * p_curr.z + p_prev.z) / (eps**2)

            gz = _wrapped_angle_diff(_yaw(p_next), _yaw(p_prev)) / (2 * eps)

        samples.append(
            ImuSample(
                t=t,
                ax=ax + rng.gauss(0.0, accel_std),
                ay=ay + rng.gauss(0.0, accel_std),
                az=az + rng.gauss(0.0, accel_std),
                gx=0.0 + rng.gauss(0.0, gyro_std),
                gy=0.0 + rng.gauss(0.0, gyro_std),
                gz=gz + rng.gauss(0.0, gyro_std),
            )
        )
    return samples
