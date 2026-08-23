from __future__ import annotations

import math
import random
from dataclasses import dataclass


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
    """Subclasses implement `_position_at`; `pose_at` derives heading by
    finite-differencing position. Phase A only needs a plausible facing
    direction, not exact angular velocity, so this is deliberately generic
    rather than hand-derived per shape.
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
        self._times, self._points = self._generate_waypoints()

    def _generate_waypoints(self) -> tuple[list[float], list[tuple[float, float]]]:
        rng = random.Random(self.seed)
        half_x, half_y = self.bounds_m[0] / 2, self.bounds_m[1] / 2
        n_waypoints = max(2, int(self.duration_s / self.waypoint_interval_s) + 2)
        times = [i * self.waypoint_interval_s for i in range(n_waypoints)]
        points = [
            (rng.uniform(-half_x, half_x), rng.uniform(-half_y, half_y))
            for _ in range(n_waypoints)
        ]
        return times, points

    def _position_at(self, t: float) -> tuple[float, float, float]:
        times, points = self._times, self._points
        if t <= times[0]:
            return (points[0][0], points[0][1], 0.0)
        if t >= times[-1]:
            return (points[-1][0], points[-1][1], 0.0)
        for i in range(len(times) - 1):
            if times[i] <= t <= times[i + 1]:
                span = times[i + 1] - times[i]
                frac = (t - times[i]) / span if span > 0 else 0.0
                x = points[i][0] + frac * (points[i + 1][0] - points[i][0])
                y = points[i][1] + frac * (points[i + 1][1] - points[i][1])
                return (x, y, 0.0)
        return (points[-1][0], points[-1][1], 0.0)
