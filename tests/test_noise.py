# tests/test_noise.py
import math
import random

import pytest

from mirage.noise import generate_imu_samples, generate_pose_samples
from mirage.trajectories import LoopTrajectory, StraightLineTrajectory


def test_generate_pose_samples_count_and_spacing():
    traj = StraightLineTrajectory(speed_mps=1.0)
    samples = generate_pose_samples(
        traj, duration_s=2.0, pose_hz=10.0, pose_std_m=0.0, rng=random.Random(1)
    )
    assert len(samples) == 21  # t=0.0, 0.1, ..., 2.0 inclusive
    assert samples[0].t == pytest.approx(0.0)
    assert samples[1].t == pytest.approx(0.1)
    assert samples[-1].t == pytest.approx(2.0)


def test_generate_pose_samples_zero_noise_matches_trajectory_exactly():
    traj = StraightLineTrajectory(speed_mps=2.0)
    samples = generate_pose_samples(
        traj, duration_s=1.0, pose_hz=1.0, pose_std_m=0.0, rng=random.Random(1)
    )
    expected = traj.pose_at(1.0)
    assert samples[-1].x == pytest.approx(expected.x)
    assert samples[-1].y == pytest.approx(expected.y)


def test_generate_pose_samples_noise_changes_position_but_not_orientation():
    traj = StraightLineTrajectory(speed_mps=1.0)
    samples = generate_pose_samples(
        traj, duration_s=1.0, pose_hz=10.0, pose_std_m=0.5, rng=random.Random(1)
    )
    exact = traj.pose_at(0.5)
    noisy = samples[5]
    assert noisy.x != pytest.approx(exact.x)
    assert noisy.qw == pytest.approx(exact.qw)
    assert noisy.qz == pytest.approx(exact.qz)


def test_generate_imu_samples_straight_line_has_near_zero_acceleration():
    # Constant-velocity straight line: true acceleration should be ~0.
    traj = StraightLineTrajectory(speed_mps=2.0)
    samples = generate_imu_samples(
        traj, duration_s=2.0, imu_hz=50.0, accel_std=0.0, gyro_std=0.0, rng=random.Random(1)
    )
    mid = samples[len(samples) // 2]
    assert mid.ax == pytest.approx(0.0, abs=1e-2)
    assert mid.ay == pytest.approx(0.0, abs=1e-2)


def test_generate_imu_samples_loop_has_centripetal_acceleration():
    # Circular motion: |a| ~= speed^2 / radius, pointing toward the center.
    radius, speed = 5.0, 2.0
    traj = LoopTrajectory(radius_m=radius, speed_mps=speed)
    samples = generate_imu_samples(
        traj, duration_s=4.0, imu_hz=100.0, accel_std=0.0, gyro_std=0.0, rng=random.Random(1)
    )
    mid = samples[len(samples) // 2]
    magnitude = math.hypot(mid.ax, mid.ay)
    expected = speed**2 / radius
    assert magnitude == pytest.approx(expected, rel=0.05)


def test_generate_imu_samples_deterministic_given_same_rng_seed():
    traj = LoopTrajectory(radius_m=3.0, speed_mps=1.0)
    samples_a = generate_imu_samples(
        traj, duration_s=1.0, imu_hz=20.0, accel_std=0.1, gyro_std=0.01, rng=random.Random(99)
    )
    samples_b = generate_imu_samples(
        traj, duration_s=1.0, imu_hz=20.0, accel_std=0.1, gyro_std=0.01, rng=random.Random(99)
    )
    for a, b in zip(samples_a, samples_b):
        assert a.ax == pytest.approx(b.ax)
        assert a.gz == pytest.approx(b.gz)


def test_generate_pose_samples_handles_non_exact_duration_without_overshoot():
    # duration_s=1.06 is not an exact multiple of the 0.1s sample interval;
    # the last sample must not overshoot past duration_s (regression test for
    # a rounding bug in _time_steps).
    traj = StraightLineTrajectory(speed_mps=1.0)
    samples = generate_pose_samples(
        traj, duration_s=1.06, pose_hz=10.0, pose_std_m=0.0, rng=random.Random(1)
    )
    assert samples[-1].t <= 1.06 + 1e-9


def test_generate_imu_samples_first_sample_uses_forward_difference_no_blowup():
    # Regression test: centering the finite-difference stencil at t=0 used to
    # clamp t_prev to t itself, producing a spurious huge acceleration on the
    # first sample of every run instead of the true near-zero value.
    traj = StraightLineTrajectory(speed_mps=2.0)
    samples = generate_imu_samples(
        traj, duration_s=1.0, imu_hz=50.0, accel_std=0.0, gyro_std=0.0, rng=random.Random(1)
    )
    first = samples[0]
    assert first.ax == pytest.approx(0.0, abs=1e-2)
    assert first.ay == pytest.approx(0.0, abs=1e-2)


def test_generate_imu_samples_gyro_rate_does_not_spike_across_yaw_wrap():
    # A loop trajectory's heading passes through +/-pi; subtracting raw
    # wrapped yaw values used to produce a huge spurious gz near that
    # crossing instead of the true, roughly-constant angular rate (omega).
    # imu_hz must be high enough that some sample's +-eps (1e-3) finite-
    # difference window actually straddles the crossing point -- at a lower
    # rate (e.g. 200Hz, dt=5e-3) the discrete samples can straddle the
    # crossing between two samples without either one's narrow window ever
    # touching it, silently missing the bug. Verified empirically: at
    # imu_hz=200 the unfixed implementation's worst-case |gz| here is ~0.4
    # (no spike, false negative); at imu_hz>=1000 it reliably reaches ~3141.
    radius, speed = 5.0, 2.0
    traj = LoopTrajectory(radius_m=radius, speed_mps=speed)
    omega = speed / radius
    period = 2 * math.pi / omega
    samples = generate_imu_samples(
        traj, duration_s=period, imu_hz=1000.0, accel_std=0.0, gyro_std=0.0, rng=random.Random(1)
    )
    for s in samples:
        assert abs(s.gz) < abs(omega) + 0.5


@pytest.mark.parametrize(
    "duration, hz, count, last",
    [
        (0.29, 100, 30, 0.29),
        (0.3, 10, 4, 0.3),
        (3.75, 8.8, 34, 3.75),
        (0.2899999999999999, 100, 29, 0.28),
    ],
)
def test_decimal_sample_endpoints(duration, hz, count, last):
    samples = generate_pose_samples(StraightLineTrajectory(1), duration, hz, 0, random.Random(1))
    assert len(samples) == count
    assert samples[-1].t == last
    assert samples[-1].t <= duration


def test_loop_acceleration_is_constant_in_body_frame():
    traj = LoopTrajectory(radius_m=5, speed_mps=2)
    samples = generate_imu_samples(traj, 16, 10, 0, 0, random.Random(1))
    for sample in samples:
        assert sample.ax == pytest.approx(0, abs=2e-5)
        assert sample.ay == pytest.approx(0.8, abs=1e-6)


def test_accelerometer_noise_is_added_in_body_axes():
    traj = LoopTrajectory(radius_m=5, speed_mps=2)
    sample = generate_imu_samples(traj, 1, 10, 0.1, 0, random.Random(1))[0]
    rng = random.Random(1)
    assert sample.ax == pytest.approx(rng.gauss(0, 0.1), abs=2e-5)
    assert sample.ay == pytest.approx(0.8 + rng.gauss(0, 0.1), abs=1e-6)


def test_rotating_body_acceleration_back_and_integrating_recovers_path():
    traj = LoopTrajectory(radius_m=5, speed_mps=2)
    samples = generate_imu_samples(traj, 5, 1000, 0, 0, random.Random(1))
    dt = 0.001
    x, y, vx, vy = 5, 0, 0, 2
    for sample in samples:
        pose = traj.pose_at(sample.t)
        assert (x, y) == pytest.approx((pose.x, pose.y), abs=1e-6)
        yaw = 2 * math.atan2(pose.qz, pose.qw)
        c, s = math.cos(yaw), math.sin(yaw)
        ax = c * sample.ax - s * sample.ay
        ay = s * sample.ax + c * sample.ay
        if sample.t == 0:
            vx -= ax * dt / 2
            vy -= ay * dt / 2
        vx += ax * dt
        vy += ay * dt
        x += vx * dt
        y += vy * dt
