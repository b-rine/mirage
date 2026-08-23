import random

import pytest

from mirage.faults import FaultEvent
from mirage.noise import generate_imu_samples, generate_pose_samples
from mirage.scenario import ScenarioError, load_scenario
from mirage.trajectories import StraightLineTrajectory

TRAJ = StraightLineTrajectory(speed_mps=1.0)
SPIKE = FaultEvent(t=1.0, type="noise_spike", duration_s=1.0, magnitude=5.0)


def _poses(faults, seed=7, pose_std=0.0):
    return generate_pose_samples(TRAJ, 3.0, 10.0, pose_std, random.Random(seed), faults)


def test_noise_spike_is_a_known_fault_type():
    assert FaultEvent(t=0.0, type="noise_spike", duration_s=1.0, magnitude=1.0).magnitude == 1.0


def test_noise_spike_perturbs_samples_inside_its_window():
    spiked = _poses([SPIKE])
    inside = [s for s in spiked if 1.0 <= s.t < 2.0]
    assert inside, "fixture must produce samples inside the window"
    assert all(s.x != TRAJ.pose_at(s.t).x for s in inside)


def test_noise_spike_leaves_samples_outside_its_window_untouched():
    spiked = _poses([SPIKE])
    outside = [s for s in spiked if not (1.0 <= s.t < 2.0)]
    assert all(s.x == pytest.approx(TRAJ.pose_at(s.t).x) for s in outside)


def test_noise_spike_adds_to_base_noise_rather_than_multiplying_it():
    # every shipped scenario is free to set a zero base std; a multiplicative
    # spike would silently do nothing there
    zero_base = _poses([SPIKE], pose_std=0.0)
    inside = [s for s in zero_base if 1.0 <= s.t < 2.0]
    assert max(abs(s.x - TRAJ.pose_at(s.t).x) for s in inside) > 0.5


def test_noise_spike_widens_spread_relative_to_no_fault():
    clean = _poses([])
    spiked = _poses([SPIKE])
    window = lambda ss: [abs(s.x - TRAJ.pose_at(s.t).x) for s in ss if 1.0 <= s.t < 2.0]
    assert max(window(spiked)) > max(window(clean))


def test_noise_spike_applies_to_imu_samples_too():
    clean = generate_imu_samples(TRAJ, 3.0, 10.0, 0.0, 0.0, random.Random(7), [])
    spiked = generate_imu_samples(TRAJ, 3.0, 10.0, 0.0, 0.0, random.Random(7), [SPIKE])
    inside_clean = [s for s in clean if 1.0 <= s.t < 2.0]
    inside_spiked = [s for s in spiked if 1.0 <= s.t < 2.0]
    assert any(a.gx != b.gx for a, b in zip(inside_clean, inside_spiked))


def test_scenario_parses_noise_spike_with_magnitude(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(
        "name: spike\nduration_s: 3\ntrajectory: {type: straight_line, speed_mps: 1}\n"
        "sensors: {pose_hz: 10, imu_hz: 10}\n"
        "faults:\n  - t: 1.0\n    type: noise_spike\n    duration_s: 1.0\n    magnitude: 5.0\n"
    )
    fault = load_scenario(str(path)).faults[0]
    assert (fault.type, fault.magnitude) == ("noise_spike", 5.0)


def test_noise_spike_without_magnitude_rejected(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(
        "name: spike\nduration_s: 3\ntrajectory: {type: straight_line, speed_mps: 1}\n"
        "sensors: {pose_hz: 10, imu_hz: 10}\n"
        "faults:\n  - t: 1.0\n    type: noise_spike\n    duration_s: 1.0\n"
    )
    with pytest.raises(ScenarioError, match="magnitude"):
        load_scenario(str(path))
