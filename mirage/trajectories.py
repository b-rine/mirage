from __future__ import annotations

import math
import random
from dataclasses import dataclass


IMU_EPS = 1e-3


@dataclass(frozen=True)
class Pose:
    t: float
    x: float
    y: float
    z: float
    qw: float
    qx: float
    qy: float
    qz: float


def _yaw_to_quat(yaw: float) -> tuple[float, float, float, float]:
    return (math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2))


class Trajectory:
    """Subclasses implement `_position_at`. For every shape, `pose_at`
    estimates heading from two nearby positions using a forward difference.
    """

    _HEADING_EPS = 1e-4
    TYPE_NAME = "unknown"

    def _position_at(self, t: float) -> tuple[float, float, float]:
        raise NotImplementedError

    def pose_at(self, t: float) -> Pose:
        x, y, z = self._position_at(t)
        x2, y2, _ = self._position_at(t + self._HEADING_EPS)
        if (x2, y2) == (x, y):
            yaw = 0.0
        else:
            yaw = math.atan2(y2 - y, x2 - x)
        qw, qx, qy, qz = _yaw_to_quat(yaw)
        return Pose(t=t, x=x, y=y, z=z, qw=qw, qx=qx, qy=qy, qz=qz)


class LoopTrajectory(Trajectory):
    TYPE_NAME = "loop"

    def __init__(self, radius_m: float, speed_mps: float):
        if radius_m <= 0:
            raise ValueError("radius_m must be positive")
        if speed_mps <= 0:
            raise ValueError("speed_mps must be positive")
        self.radius_m = radius_m
        self.speed_mps = speed_mps
        self._omega = speed_mps / radius_m

    def _position_at(self, t: float) -> tuple[float, float, float]:
        theta = self._omega * t
        return (
            self.radius_m * math.cos(theta),
            self.radius_m * math.sin(theta),
            0.0,
        )


class StraightLineTrajectory(Trajectory):
    TYPE_NAME = "straight_line"

    def __init__(self, speed_mps: float, heading_rad: float = 0.0):
        if speed_mps <= 0:
            raise ValueError("speed_mps must be positive")
        self.speed_mps = speed_mps
        self.heading_rad = heading_rad

    def _position_at(self, t: float) -> tuple[float, float, float]:
        d = self.speed_mps * t
        return (d * math.cos(self.heading_rad), d * math.sin(self.heading_rad), 0.0)


class FigureEightTrajectory(Trajectory):
    TYPE_NAME = "figure_eight"

    def __init__(self, scale_m: float, speed_mps: float):
        if scale_m <= 0:
            raise ValueError("scale_m must be positive")
        if speed_mps <= 0:
            raise ValueError("speed_mps must be positive")
        self.scale_m = scale_m
        self.speed_mps = speed_mps
        self._omega = speed_mps / scale_m

    def _position_at(self, t: float) -> tuple[float, float, float]:
        theta = self._omega * t
        x = self.scale_m * math.sin(theta)
        y = self.scale_m * math.sin(theta) * math.cos(theta)
        return (x, y, 0.0)


class RandomWalkTrajectory(Trajectory):
    TYPE_NAME = "random_walk"

    def __init__(
        self,
        duration_s: float,
        bounds_m: tuple[float, float],
        seed: int,
        waypoint_interval_s: float = 2.0,
    ):
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")
        if waypoint_interval_s <= 0:
            raise ValueError("waypoint_interval_s must be positive")
        self.duration_s = duration_s
        self.bounds_m = bounds_m
        self.seed = seed
        self.waypoint_interval_s = waypoint_interval_s
        self._points = self._generate_waypoints()

    @classmethod
    def waypoint_count(cls, duration_s: float, interval_s: float) -> int:
        # The forward IMU stencil and each pose's heading look past the last sample.
        last_t = duration_s + 3 * IMU_EPS + cls._HEADING_EPS
        return int(last_t / interval_s) + 4

    def _generate_waypoints(self) -> list[tuple[float, float]]:
        rng = random.Random(self.seed)
        half_x, half_y = self.bounds_m[0] / 2, self.bounds_m[1] / 2
        return [
            (rng.uniform(-half_x, half_x), rng.uniform(-half_y, half_y))
            for _ in range(self.waypoint_count(self.duration_s, self.waypoint_interval_s))
        ]

    def _position_at(self, t: float) -> tuple[float, float, float]:
        u = max(0.0, t / self.waypoint_interval_s)
        if u >= len(self._points) - 3:
            i, u = len(self._points) - 4, 1.0
        else:
            i = int(u)
            u -= i
        a, b, c, d = self._points[i : i + 4]
        # Uniform cubic B-spline basis.
        w0 = (1 - u)**3 / 6
        w1 = (4 - 6 * u**2 + 3 * u**3) / 6
        w2 = (1 + 3 * u + 3 * u**2 - 3 * u**3) / 6
        w3 = u**3 / 6
        x = w0 * a[0] + w1 * b[0] + w2 * c[0] + w3 * d[0]
        y = w0 * a[1] + w1 * b[1] + w2 * c[1] + w3 * d[1]
        return (x, y, 0.0)
