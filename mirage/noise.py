# mirage/noise.py
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from fractions import Fraction

from mirage.faults import FaultEvent, extra_noise_std
from mirage.trajectories import IMU_EPS, Trajectory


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


def sample_intervals(duration_s: float, hz: float) -> Fraction:
    return Fraction(str(duration_s)) * Fraction(str(hz))


def _time_steps(duration_s: float, hz: float) -> list[float]:
    intervals = sample_intervals(duration_s, hz)
    rate = Fraction(str(hz))
    num, den = rate.numerator, rate.denominator
    times = [i * den / num for i in range(int(intervals) + 1)]
    times[-1] = duration_s if intervals.is_integer() else min(times[-1], duration_s)
    return times


def generate_pose_samples(
    trajectory: Trajectory,
    duration_s: float,
    pose_hz: float,
    pose_std_m: float,
    rng: random.Random,
    faults: list[FaultEvent] | None = None,
) -> list[PoseSample]:
    faults = faults or []
    samples = []
    for t in _time_steps(duration_s, pose_hz):
        pose = trajectory.pose_at(t)
        std = pose_std_m + extra_noise_std(faults, t)
        samples.append(
            PoseSample(
                t=t,
                x=pose.x + rng.gauss(0.0, std),
                y=pose.y + rng.gauss(0.0, std),
                z=pose.z + rng.gauss(0.0, std),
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
    """Shortest signed angular difference a - b, wrapped to [-pi, pi] (raw subtraction breaks at the +-pi crossing)."""
    return math.atan2(math.sin(a - b), math.cos(a - b))


def generate_imu_samples(
    trajectory: Trajectory,
    duration_s: float,
    imu_hz: float,
    accel_std: float,
    gyro_std: float,
    rng: random.Random,
    faults: list[FaultEvent] | None = None,
) -> list[ImuSample]:
    faults = faults or []
    eps = IMU_EPS
    samples = []
    for t in _time_steps(duration_s, imu_hz):
        if t - eps < 0.0:
            # Four points estimate acceleration at t itself, not t + eps.
            p0 = trajectory.pose_at(t)
            p1 = trajectory.pose_at(t + eps)
            p2 = trajectory.pose_at(t + 2 * eps)
            p3 = trajectory.pose_at(t + 3 * eps)
            yaw = _yaw(p0)
            ax = (2 * p0.x - 5 * p1.x + 4 * p2.x - p3.x) / (eps**2)
            ay = (2 * p0.y - 5 * p1.y + 4 * p2.y - p3.y) / (eps**2)
            az = (2 * p0.z - 5 * p1.z + 4 * p2.z - p3.z) / (eps**2)
            gz = _wrapped_angle_diff(_yaw(p1), yaw) / eps
        else:
            p_prev = trajectory.pose_at(t - eps)
            p_curr = trajectory.pose_at(t)
            yaw = _yaw(p_curr)
            p_next = trajectory.pose_at(t + eps)

            ax = (p_next.x - 2 * p_curr.x + p_prev.x) / (eps**2)
            ay = (p_next.y - 2 * p_curr.y + p_prev.y) / (eps**2)
            az = (p_next.z - 2 * p_curr.z + p_prev.z) / (eps**2)

            gz = _wrapped_angle_diff(_yaw(p_next), _yaw(p_prev)) / (2 * eps)

        c, s = math.cos(yaw), math.sin(yaw)
        ax, ay = c * ax + s * ay, -s * ax + c * ay
        extra = extra_noise_std(faults, t)
        a_std, g_std = accel_std + extra, gyro_std + extra
        samples.append(
            ImuSample(
                t=t,
                ax=ax + rng.gauss(0.0, a_std),
                ay=ay + rng.gauss(0.0, a_std),
                az=az + rng.gauss(0.0, a_std),
                gx=0.0 + rng.gauss(0.0, g_std),
                gy=0.0 + rng.gauss(0.0, g_std),
                gz=gz + rng.gauss(0.0, g_std),
            )
        )
    return samples
