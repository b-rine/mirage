# mirage/scenario.py
from __future__ import annotations

from dataclasses import dataclass, field

import yaml

from mirage.faults import FaultEvent
from mirage.trajectories import (
    FigureEightTrajectory,
    LoopTrajectory,
    RandomWalkTrajectory,
    StraightLineTrajectory,
    Trajectory,
)


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class NoiseConfig:
    pose_std_m: float = 0.0
    imu_accel_std: float = 0.0
    imu_gyro_std: float = 0.0


@dataclass(frozen=True)
class SensorConfig:
    pose_hz: float
    imu_hz: float
    noise: NoiseConfig = field(default_factory=NoiseConfig)


@dataclass(frozen=True)
class Scenario:
    name: str
    duration_s: float
    trajectory: Trajectory
    sensors: SensorConfig
    faults: list[FaultEvent]


def _build_trajectory(traj_cfg: dict, duration_s: float) -> Trajectory:
    traj_type = traj_cfg.get("type")
    params = {k: v for k, v in traj_cfg.items() if k != "type"}
    if traj_type == "loop":
        return LoopTrajectory(radius_m=params["radius_m"], speed_mps=params["speed_mps"])
    if traj_type == "straight_line":
        return StraightLineTrajectory(
            speed_mps=params["speed_mps"], heading_rad=params.get("heading_rad", 0.0)
        )
    if traj_type == "figure_eight":
        return FigureEightTrajectory(scale_m=params["scale_m"], speed_mps=params["speed_mps"])
    if traj_type == "random_walk":
        return RandomWalkTrajectory(
            duration_s=duration_s,
            bounds_m=tuple(params["bounds_m"]),
            seed=params["seed"],
            waypoint_interval_s=params.get("waypoint_interval_s", 2.0),
        )
    raise ScenarioError(
        f"Unknown trajectory type '{traj_type}'; "
        "expected one of: loop, straight_line, figure_eight, random_walk"
    )


def load_scenario(path: str) -> Scenario:
    with open(path) as f:
        raw = yaml.safe_load(f)

    # Every required-field lookup — top-level and nested (trajectory params,
    # sensor rates, fault fields) — must go through this one try block so a
    # missing field anywhere in the document raises ScenarioError, never a
    # bare KeyError. Building the trajectory and sensor config lives inside
    # the block for exactly this reason: `_build_trajectory` and the
    # `sensors_raw[...]` lookups below can each raise their own KeyError for
    # a missing type-specific param (e.g. `radius_m`) or sensor rate (e.g.
    # `imu_hz`).
    try:
        name = raw["name"]
        duration_s = float(raw["duration_s"])
        sensors_raw = raw["sensors"]
        trajectory_raw = raw["trajectory"]
        trajectory = _build_trajectory(trajectory_raw, duration_s)
        noise_raw = sensors_raw.get("noise", {})
        noise = NoiseConfig(
            pose_std_m=noise_raw.get("pose_std_m", 0.0),
            imu_accel_std=noise_raw.get("imu_accel_std", 0.0),
            imu_gyro_std=noise_raw.get("imu_gyro_std", 0.0),
        )
        sensors = SensorConfig(
            pose_hz=float(sensors_raw["pose_hz"]),
            imu_hz=float(sensors_raw["imu_hz"]),
            noise=noise,
        )
        faults = [
            FaultEvent(
                t=float(f["t"]),
                type=f["type"],
                duration_s=float(f.get("duration_s", 0.0)),
            )
            for f in raw.get("faults", [])
        ]
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        # KeyError: a required field is missing anywhere in the document.
        # TypeError: the document is empty (raw is None) or a required
        # section isn't the shape expected (e.g. a list where a mapping is
        # expected). AttributeError: a section that should be a mapping is
        # some other type (e.g. `sensors: "oops"`, whose .get() doesn't
        # exist). ValueError: covers FaultEvent's own unknown-fault-type
        # check (and ScenarioError itself, raised by _build_trajectory for an
        # unknown trajectory type, is a ValueError subclass -- re-wrapping it
        # here is redundant but harmless). Every one of these is a malformed
        # *input file* problem, not a programming bug, so all of them must
        # surface as ScenarioError -- never a bare exception -- per this
        # function's documented contract.
        raise ScenarioError(f"Invalid or malformed scenario file: {e}") from e

    return Scenario(
        name=name,
        duration_s=duration_s,
        trajectory=trajectory,
        sensors=sensors,
        faults=faults,
    )
