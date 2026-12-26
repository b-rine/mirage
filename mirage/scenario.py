# mirage/scenario.py
from __future__ import annotations

import math
from dataclasses import dataclass, field

import yaml

from mirage.faults import MAGNITUDE_FAULT_TYPES, WINDOWED_FAULT_TYPES, FaultEvent
from mirage.noise import sample_intervals
from mirage.trajectories import (
    FigureEightTrajectory,
    LoopTrajectory,
    RandomWalkTrajectory,
    StraightLineTrajectory,
    Trajectory,
)


MAX_SAMPLES = 10_000_000


class ScenarioError(ValueError):
    pass


def _number(value, field_name: str) -> float:
    if isinstance(value, bool):
        raise ScenarioError(f"'{field_name}' must be a number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as e:
        raise ScenarioError(f"'{field_name}' must be a number, got {value!r}") from e
    if not math.isfinite(number):
        # Balise types record `t` as allow_inf_nan=False, so a NaN that reaches
        # the wire is a 422 from the server rather than a local error
        raise ScenarioError(f"'{field_name}' must be finite, got {value!r}")
    return number


def _positive(value, field_name: str) -> float:
    number = _number(value, field_name)
    if number <= 0:
        raise ScenarioError(f"'{field_name}' must be greater than 0, got {number}")
    return number


def _non_negative(value, field_name: str) -> float:
    number = _number(value, field_name)
    if number < 0:
        raise ScenarioError(f"'{field_name}' must be 0 or greater, got {number}")
    return number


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
    seed: int | None = None


def _build_trajectory(traj_cfg: dict, duration_s: float) -> Trajectory:
    traj_type = traj_cfg.get("type")
    params = {k: v for k, v in traj_cfg.items() if k != "type"}
    if traj_type == "loop":
        return LoopTrajectory(
            radius_m=_positive(params["radius_m"], "radius_m"),
            speed_mps=_positive(params["speed_mps"], "speed_mps"),
        )
    if traj_type == "straight_line":
        return StraightLineTrajectory(
            speed_mps=_positive(params["speed_mps"], "speed_mps"),
            heading_rad=_number(params.get("heading_rad", 0.0), "heading_rad"),
        )
    if traj_type == "figure_eight":
        return FigureEightTrajectory(
            scale_m=_positive(params["scale_m"], "scale_m"),
            speed_mps=_positive(params["speed_mps"], "speed_mps"),
        )
    if traj_type == "random_walk":
        bounds = params["bounds_m"]
        if len(bounds) != 2:
            raise ScenarioError(f"'bounds_m' must be a pair [x, y], got {bounds!r}")
        waypoint_interval_s = _positive(
            params.get("waypoint_interval_s", 2.0), "waypoint_interval_s"
        )
        if RandomWalkTrajectory.waypoint_count(duration_s, waypoint_interval_s) > MAX_SAMPLES:
            raise ScenarioError(
                f"'waypoint_interval_s' gives more than {MAX_SAMPLES} waypoints over 'duration_s'"
            )
        seed = params["seed"]
        if type(seed) is not int:
            raise ScenarioError(f"'trajectory.seed' must be an integer, got {seed!r}")
        return RandomWalkTrajectory(
            duration_s=duration_s,
            bounds_m=(_positive(bounds[0], "bounds_m[0]"), _positive(bounds[1], "bounds_m[1]")),
            seed=seed,
            waypoint_interval_s=waypoint_interval_s,
        )
    raise ScenarioError(
        f"Unknown trajectory type '{traj_type}'; "
        "expected one of: loop, straight_line, figure_eight, random_walk"
    )


def _build_fault(raw: dict) -> FaultEvent:
    fault_type = raw["type"]
    t = _non_negative(raw["t"], "faults[].t")
    duration_s = _non_negative(raw.get("duration_s", 0.0), "faults[].duration_s")
    if fault_type in WINDOWED_FAULT_TYPES and duration_s <= 0:
        raise ScenarioError(
            f"fault '{fault_type}' spans a window, so its 'duration_s' must be "
            f"greater than 0, got {duration_s}"
        )
    magnitude = _non_negative(raw.get("magnitude", 0.0), "faults[].magnitude")
    if fault_type in MAGNITUDE_FAULT_TYPES and magnitude <= 0:
        raise ScenarioError(
            f"fault '{fault_type}' needs a 'magnitude' greater than 0, got {magnitude}"
        )
    return FaultEvent(t=t, type=fault_type, duration_s=duration_s, magnitude=magnitude)


def load_scenario(path: str) -> Scenario:
    try:
        with open(path) as f:
            raw_text = f.read()
    except OSError as e:
        raise ScenarioError(f"Could not read scenario file '{path}': {e.strerror}") from e

    try:
        raw = yaml.safe_load(raw_text)
        name = raw["name"]
        if not isinstance(name, str) or not name.strip():
            raise ScenarioError(f"'name' must be a non-empty string, got {name!r}")
        duration_s = _positive(raw["duration_s"], "duration_s")
        sensors_raw = raw["sensors"]
        trajectory_raw = raw["trajectory"]
        trajectory = _build_trajectory(trajectory_raw, duration_s)
        noise_raw = sensors_raw.get("noise", {})
        noise = NoiseConfig(
            pose_std_m=_non_negative(noise_raw.get("pose_std_m", 0.0), "pose_std_m"),
            imu_accel_std=_non_negative(noise_raw.get("imu_accel_std", 0.0), "imu_accel_std"),
            imu_gyro_std=_non_negative(noise_raw.get("imu_gyro_std", 0.0), "imu_gyro_std"),
        )
        sensors = SensorConfig(
            pose_hz=_positive(sensors_raw["pose_hz"], "pose_hz"),
            imu_hz=_positive(sensors_raw["imu_hz"], "imu_hz"),
            noise=noise,
        )
        for name_hz, hz in (("pose_hz", sensors.pose_hz), ("imu_hz", sensors.imu_hz)):
            if sample_intervals(duration_s, hz) >= MAX_SAMPLES:
                raise ScenarioError(
                    f"'{name_hz}' gives more than {MAX_SAMPLES} samples over 'duration_s'"
                )
        faults = [_build_fault(f) for f in raw.get("faults", [])]
        seed = raw.get("seed")
        if seed is not None and type(seed) is not int:
            raise ScenarioError(f"'seed' must be an integer, got {seed!r}")
    except ScenarioError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, yaml.YAMLError) as e:
        # any malformed-input shape (missing field, empty doc, wrong type, bad YAML) -> ScenarioError
        raise ScenarioError(f"Invalid or malformed scenario file: {e}") from e

    return Scenario(
        name=name,
        duration_s=duration_s,
        trajectory=trajectory,
        sensors=sensors,
        faults=faults,
        seed=seed,
    )


def scenario_config_json(scenario: Scenario, seed: int | None = None) -> dict:
    """The scenario, flattened for a target's `config_json` — enough to
    reproduce the run from the stored record alone."""
    noise = scenario.sensors.noise
    return {
        "scenario": scenario.name,
        "seed": seed if seed is not None else scenario.seed,
        "duration_s": scenario.duration_s,
        "trajectory": {
            "type": scenario.trajectory.TYPE_NAME,
            **{k: v for k, v in vars(scenario.trajectory).items() if not k.startswith("_")},
        },
        "sensors": {
            "pose_hz": scenario.sensors.pose_hz,
            "imu_hz": scenario.sensors.imu_hz,
            "noise": {
                "pose_std_m": noise.pose_std_m,
                "imu_accel_std": noise.imu_accel_std,
                "imu_gyro_std": noise.imu_gyro_std,
            },
        },
        "faults": [
            {"t": f.t, "type": f.type, "duration_s": f.duration_s, "magnitude": f.magnitude}
            for f in scenario.faults
        ],
    }
