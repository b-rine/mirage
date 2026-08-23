import pytest

from mirage.scenario import ScenarioError, load_scenario

BASE = """
name: v
duration_s: {duration}
trajectory:
  type: {traj}
sensors:
  pose_hz: {pose_hz}
  imu_hz: {imu_hz}
  noise:
    pose_std_m: {pose_std}
{faults}
"""


def _write(tmp_path, **kw):
    kw.setdefault("duration", 1.0)
    kw.setdefault("traj", "straight_line\n  speed_mps: 1.0")
    kw.setdefault("pose_hz", 10)
    kw.setdefault("imu_hz", 10)
    kw.setdefault("pose_std", 0.0)
    kw.setdefault("faults", "")
    path = tmp_path / "s.yaml"
    path.write_text(BASE.format(**kw))
    return str(path)


@pytest.mark.parametrize("duration", [0, -5, "-0.5"])
def test_nonpositive_duration_rejected(tmp_path, duration):
    with pytest.raises(ScenarioError, match="duration_s"):
        load_scenario(_write(tmp_path, duration=duration))


@pytest.mark.parametrize("hz", [0, -1])
def test_nonpositive_pose_hz_rejected(tmp_path, hz):
    with pytest.raises(ScenarioError, match="pose_hz"):
        load_scenario(_write(tmp_path, pose_hz=hz))


@pytest.mark.parametrize("hz", [0, -1])
def test_nonpositive_imu_hz_rejected(tmp_path, hz):
    with pytest.raises(ScenarioError, match="imu_hz"):
        load_scenario(_write(tmp_path, imu_hz=hz))


def test_negative_noise_std_rejected(tmp_path):
    with pytest.raises(ScenarioError, match="pose_std_m"):
        load_scenario(_write(tmp_path, pose_std=-0.1))


def test_non_finite_value_rejected(tmp_path):
    with pytest.raises(ScenarioError, match="finite"):
        load_scenario(_write(tmp_path, duration=".nan"))


def test_infinite_value_rejected(tmp_path):
    with pytest.raises(ScenarioError, match="finite"):
        load_scenario(_write(tmp_path, duration=".inf"))


def test_empty_name_rejected(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text("name: ''\nduration_s: 1\ntrajectory: {type: straight_line, speed_mps: 1}\n"
                    "sensors: {pose_hz: 10, imu_hz: 10}\n")
    with pytest.raises(ScenarioError, match="name"):
        load_scenario(str(path))


def test_negative_fault_time_rejected(tmp_path):
    faults = "faults:\n  - t: -1\n    type: network_drop\n    duration_s: 1"
    with pytest.raises(ScenarioError, match="t"):
        load_scenario(_write(tmp_path, faults=faults))


def test_windowed_fault_with_zero_duration_rejected(tmp_path):
    faults = "faults:\n  - t: 0.2\n    type: sensor_dropout\n    duration_s: 0"
    with pytest.raises(ScenarioError, match="duration_s"):
        load_scenario(_write(tmp_path, faults=faults))


def test_instant_fault_without_duration_is_allowed(tmp_path):
    faults = "faults:\n  - t: 0.2\n    type: duplicate_batch"
    scenario = load_scenario(_write(tmp_path, faults=faults))
    assert scenario.faults[0].duration_s == 0.0


def test_nonpositive_random_walk_bounds_rejected(tmp_path):
    traj = "random_walk\n  bounds_m: [0, 10]\n  seed: 1"
    with pytest.raises(ScenarioError, match="bounds_m"):
        load_scenario(_write(tmp_path, traj=traj))


def test_valid_scenario_still_loads(tmp_path):
    scenario = load_scenario(_write(tmp_path))
    assert scenario.duration_s == 1.0
