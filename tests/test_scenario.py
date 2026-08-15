# tests/test_scenario.py
import pytest

from mirage.scenario import ScenarioError, load_scenario
from mirage.trajectories import LoopTrajectory, RandomWalkTrajectory


LOOP_SCENARIO = """
name: network-flaky-loop
duration_s: 120
trajectory:
  type: loop
  radius_m: 5
  speed_mps: 1.2
sensors:
  pose_hz: 30
  imu_hz: 200
  noise:
    pose_std_m: 0.02
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - t: 30
    type: network_drop
    duration_s: 5
  - t: 80
    type: duplicate_batch
"""

RANDOM_WALK_SCENARIO = """
name: bounded-wander
duration_s: 30
trajectory:
  type: random_walk
  bounds_m: [10, 10]
  seed: 42
sensors:
  pose_hz: 10
  imu_hz: 50
"""

MISSING_FIELD_SCENARIO = """
name: broken
trajectory:
  type: loop
  radius_m: 5
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 50
"""

MISSING_TRAJECTORY_PARAM_SCENARIO = """
name: broken
duration_s: 10
trajectory:
  type: loop
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 50
"""

MISSING_SENSOR_FIELD_SCENARIO = """
name: broken
duration_s: 10
trajectory:
  type: loop
  radius_m: 5
  speed_mps: 1.0
sensors:
  pose_hz: 10
"""

UNKNOWN_TRAJECTORY_SCENARIO = """
name: broken
duration_s: 10
trajectory:
  type: teleport
sensors:
  pose_hz: 10
  imu_hz: 50
"""

UNKNOWN_FAULT_TYPE_SCENARIO = """
name: broken
duration_s: 10
trajectory:
  type: loop
  radius_m: 5
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 50
faults:
  - t: 1
    type: not_a_real_fault
"""


def test_load_scenario_parses_loop_with_faults(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(LOOP_SCENARIO)
    scenario = load_scenario(str(path))
    assert scenario.name == "network-flaky-loop"
    assert scenario.duration_s == 120
    assert isinstance(scenario.trajectory, LoopTrajectory)
    assert scenario.trajectory.radius_m == 5
    assert scenario.sensors.pose_hz == 30
    assert scenario.sensors.noise.pose_std_m == 0.02
    assert len(scenario.faults) == 2
    assert scenario.faults[0].type == "network_drop"
    assert scenario.faults[0].duration_s == 5


def test_load_scenario_defaults_noise_to_zero_when_omitted(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(RANDOM_WALK_SCENARIO)
    scenario = load_scenario(str(path))
    assert isinstance(scenario.trajectory, RandomWalkTrajectory)
    assert scenario.sensors.noise.pose_std_m == 0.0
    assert scenario.faults == []


def test_load_scenario_missing_required_field_raises(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(MISSING_FIELD_SCENARIO)
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_missing_trajectory_param_raises(tmp_path):
    # radius_m omitted for a `loop` trajectory — must raise ScenarioError,
    # not a bare KeyError, same as a missing top-level field.
    path = tmp_path / "scenario.yaml"
    path.write_text(MISSING_TRAJECTORY_PARAM_SCENARIO)
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_missing_sensor_field_raises(tmp_path):
    # imu_hz omitted from sensors — must raise ScenarioError, not a bare
    # KeyError.
    path = tmp_path / "scenario.yaml"
    path.write_text(MISSING_SENSOR_FIELD_SCENARIO)
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_unknown_trajectory_type_raises(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(UNKNOWN_TRAJECTORY_SCENARIO)
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_empty_document_raises(tmp_path):
    # An empty YAML file parses to None, not {} -- raw["name"] on None must
    # surface as ScenarioError (a TypeError), not a bare traceback.
    path = tmp_path / "scenario.yaml"
    path.write_text("")
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_unknown_fault_type_raises(tmp_path):
    # FaultEvent.__post_init__ raises a bare ValueError for an unknown fault
    # type; load_scenario must still wrap it as ScenarioError.
    path = tmp_path / "scenario.yaml"
    path.write_text(UNKNOWN_FAULT_TYPE_SCENARIO)
    with pytest.raises(ScenarioError):
        load_scenario(str(path))


def test_load_scenario_invalid_yaml_syntax_raises_scenario_error(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text("name: broken\n  bad indent: [unclosed")
    with pytest.raises(ScenarioError):
        load_scenario(str(path))
