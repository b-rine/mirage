import math

import pytest

from mirage.trajectories import (
    FigureEightTrajectory,
    LoopTrajectory,
    RandomWalkTrajectory,
    StraightLineTrajectory,
)


def test_loop_position_at_t0():
    traj = LoopTrajectory(radius_m=5.0, speed_mps=1.0)
    pose = traj.pose_at(0.0)
    assert pose.x == pytest.approx(5.0)
    assert pose.y == pytest.approx(0.0)
    assert pose.z == pytest.approx(0.0)


def test_loop_position_after_quarter_period():
    # omega = speed / radius = 1/5 rad/s; quarter period = (2*pi/omega)/4
    traj = LoopTrajectory(radius_m=5.0, speed_mps=1.0)
    omega = 1.0 / 5.0
    t_quarter = (2 * math.pi / omega) / 4
    pose = traj.pose_at(t_quarter)
    assert pose.x == pytest.approx(0.0, abs=1e-6)
    assert pose.y == pytest.approx(5.0, abs=1e-6)


def test_loop_orientation_faces_direction_of_travel_at_t0():
    # At t=0 on the loop (starting at (radius, 0)), motion is in +y direction,
    # so yaw should be +90 degrees (pi/2): quaternion (qw=cos(pi/4), qz=sin(pi/4)).
    traj = LoopTrajectory(radius_m=5.0, speed_mps=1.0)
    pose = traj.pose_at(0.0)
    assert pose.qw == pytest.approx(math.cos(math.pi / 4), abs=1e-3)
    assert pose.qz == pytest.approx(math.sin(math.pi / 4), abs=1e-3)
    assert pose.qx == pytest.approx(0.0, abs=1e-9)
    assert pose.qy == pytest.approx(0.0, abs=1e-9)


def test_loop_rejects_nonpositive_radius():
    with pytest.raises(ValueError):
        LoopTrajectory(radius_m=0.0, speed_mps=1.0)


def test_straight_line_moves_along_heading():
    traj = StraightLineTrajectory(speed_mps=2.0, heading_rad=0.0)
    pose = traj.pose_at(3.0)
    assert pose.x == pytest.approx(6.0)
    assert pose.y == pytest.approx(0.0, abs=1e-9)


def test_straight_line_at_45_degrees():
    traj = StraightLineTrajectory(speed_mps=math.sqrt(2), heading_rad=math.pi / 4)
    pose = traj.pose_at(1.0)
    assert pose.x == pytest.approx(1.0, abs=1e-6)
    assert pose.y == pytest.approx(1.0, abs=1e-6)


def test_figure_eight_starts_at_origin():
    traj = FigureEightTrajectory(scale_m=3.0, speed_mps=1.0)
    pose = traj.pose_at(0.0)
    assert pose.x == pytest.approx(0.0, abs=1e-9)
    assert pose.y == pytest.approx(0.0, abs=1e-9)


def test_random_walk_is_deterministic_given_seed():
    traj_a = RandomWalkTrajectory(duration_s=10.0, bounds_m=(4.0, 4.0), seed=42)
    traj_b = RandomWalkTrajectory(duration_s=10.0, bounds_m=(4.0, 4.0), seed=42)
    for t in (0.0, 1.5, 3.0, 7.25):
        pose_a = traj_a.pose_at(t)
        pose_b = traj_b.pose_at(t)
        assert pose_a.x == pytest.approx(pose_b.x)
        assert pose_a.y == pytest.approx(pose_b.y)


def test_random_walk_stays_within_bounds():
    traj = RandomWalkTrajectory(duration_s=20.0, bounds_m=(6.0, 6.0), seed=7)
    for i in range(200):
        t = i * 0.1
        pose = traj.pose_at(t)
        assert -3.0 <= pose.x <= 3.0
        assert -3.0 <= pose.y <= 3.0


def test_random_walk_has_continuous_velocity_and_acceleration_at_knots():
    traj = RandomWalkTrajectory(4, (6, 6), seed=7)
    h = 1e-4
    for t in (2, 4):
        poses = [traj.pose_at(t + i * h) for i in range(-2, 3)]
        for axis in ("x", "y"):
            a, b, c, d, e = [getattr(p, axis) for p in poses]
            assert (c - b) / h == pytest.approx((d - c) / h, abs=1e-3)
            assert (a - 2 * b + c) / h**2 == pytest.approx((c - 2 * d + e) / h**2, abs=1e-3)


def test_short_random_walk_uses_same_control_points_as_longer_run():
    short = RandomWalkTrajectory(0.0001, (6, 6), seed=7, waypoint_interval_s=0.0002)
    long = RandomWalkTrajectory(0.01, (6, 6), seed=7, waypoint_interval_s=0.0002)
    for t in (0, 0.0001, 0.001, 0.002, 0.003):
        assert short.pose_at(t) == long.pose_at(t)


def test_random_walk_holds_position_after_last_spline_segment():
    traj = RandomWalkTrajectory(4, (6, 6), seed=7)
    end = traj.pose_at(6)
    later = traj.pose_at(60)
    assert -3 <= end.x <= 3 and -3 <= end.y <= 3
    assert (later.x, later.y) == (end.x, end.y)


def test_random_walk_holds_its_start_before_time_zero():
    walk = RandomWalkTrajectory(4, (6, 6), 1)
    start = walk.pose_at(0)
    early = walk.pose_at(-2)
    assert (early.x, early.y) == (start.x, start.y)
