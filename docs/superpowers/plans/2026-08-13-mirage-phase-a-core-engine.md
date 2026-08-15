# Mirage Phase A — Core Engine (Trajectory, Noise, Faults, Generic Client, CLI) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Mirage's Phase A core: a config-driven scenario generates a synthetic pose+IMU trajectory with configurable noise and fault injection, and streams it into any backend implementing Balise's ingest contract (`POST /runs`, `PATCH /runs/{id}`, idempotent batched `POST /runs/{id}/{stream}`) via a CLI (`mirage run scenario.yaml --target <url>`).

**Architecture:** A pure-Python pipeline with no I/O until the final delivery step: `scenario.yaml` → `Trajectory` (closed-form `pose(t)`) → noisy pose/IMU samples → `Batch` objects → a fault-aware delivery plan → `IngestClient` (HTTP, retry-on-failure, idempotent resend). Each stage is a separate module with no dependency on Balise's code — only on the documented HTTP contract in `MIRAGE_OVERVIEW.md`. Delivery-level faults (network drops, duplicate resends, out-of-order delivery) are modeled as a pure transformation over a list of batches, decoupled from the actual HTTP transport, so fault logic is testable without a network. Data-level faults (sensor dropout) are applied directly to the generated sample lists.

**Tech Stack:** Python 3.11+, Typer (CLI), httpx (HTTP client, with its built-in `MockTransport` for tests — no extra mocking dependency), PyYAML (scenario config), pytest.

## Global Constraints

- Phase A generates **poses and imu only** — never `frame_meta`, `ttc_estimates`, or `fpga_metrics` (see `MIRAGE_OVERVIEW.md` "Streams (Phase A)").
- Trajectory primitives are exactly: `loop`, `straight_line`, `figure_eight`, `random_walk` — parametric, closed-form position functions; orientation (yaw) is derived by finite-differencing position, not hand-derived per shape.
- Noise is simple i.i.d. Gaussian on pose (x, y, z) and IMU (ax, ay, az, gx, gy, gz) — no bias/drift modeling in v1.
- Fault types are exactly: `network_drop`, `duplicate_batch`, `out_of_order` (delivery-level — affect how batches are sent) and `sensor_dropout` (data-level — affects the generated samples themselves). No other fault types.
- `network_drop` is implemented as: every batch whose time range overlaps the fault window independently fails its first send attempt and then retries (Task 7's `send_batch` retry loop). This is *not* a literal socket-level connectivity cut with a single buffer-and-flush recovery — it's N independent single-retries, one per affected batch. The observable outcome (`MIRAGE_OVERVIEW.md`'s "recover and deliver the backlog") is the same — all data for the window eventually lands — but the mechanism is per-batch, not a unified backlog buffer. Worth knowing before assuming `network_drop` models a real network partition.
- `batch_id` is generated once per batch and must never be regenerated on retry or duplicate-send — this is what makes idempotency testable at all (`MIRAGE_OVERVIEW.md`, Component 5 / Component on idempotency).
- The `IngestClient` must not import any Balise code — it only knows the documented HTTP contract (`POST /runs`, `PATCH /runs/{id}` with `{"mark_ended": true}`, `POST /runs/{id}/{stream}` with `{"batch_id", "records": [...]}`). Target base URL and API key are runtime configuration, never hardcoded.
- One run per CLI invocation. No multi-agent/concurrent-run orchestration in this plan (`MIRAGE_OVERVIEW.md` Non-Goals).
- Record field names must exactly match Balise's `PoseRecord`/`ImuRecord` schemas: poses = `{seq, t, x, y, z, qw, qx, qy, qz}` (`cov_json` omitted — optional, defaults to null server-side); imu = `{seq, t, ax, ay, az, gx, gy, gz}`.
- `PATCH /runs/{id}` ends a run via `{"mark_ended": true}`, not by setting `ended_at` directly — confirmed against Balise's actual `RunUpdate` schema.

## Non-Goals for This Plan

- Rendering / Isaac Sim integration (Phase B — separate plan)
- `ttc_estimates` / `fpga_metrics` generation (no honest way to simulate without a real detector/hardware — see `MIRAGE_OVERVIEW.md`)
- Multi-agent / concurrent scenarios (Escadrille's concern later)
- IMU bias/drift noise modeling
- A named scenario library (`network-flaky-loop`, etc.) — stretch, not this plan

---

## File Structure

```
mirage/
  pyproject.toml
  mirage/
    __init__.py
    trajectories.py   # Pose, Trajectory base class, Loop/StraightLine/FigureEight/RandomWalk
    noise.py           # PoseSample, ImuSample, generate_pose_samples, generate_imu_samples
    faults.py            # FaultEvent, fault type constants, apply_sensor_dropout
    batch.py               # Batch, build_pose_batches, build_imu_batches
    delivery.py              # FaultSchedule, DeliveryAction, plan_delivery
    scenario.py                # NoiseConfig, SensorConfig, Scenario, load_scenario
    client.py                    # IngestClient, DeliveryError
    cli.py                        # `mirage run scenario.yaml --target ...`
  tests/
    __init__.py
    test_trajectories.py
    test_noise.py
    test_faults.py
    test_batch.py
    test_delivery.py
    test_scenario.py
    test_client.py
    test_cli.py
    test_integration.py           # live, requires MIRAGE_TEST_BALISE_URL env var; skipped otherwise
```

Each module owns exactly one stage of the pipeline; later modules only ever import from earlier ones (no cycles).

---

### Task 1: Project scaffolding + trajectory primitives

**Files:**
- Create: `pyproject.toml`
- Create: `mirage/__init__.py`
- Create: `mirage/trajectories.py`
- Create: `tests/__init__.py`
- Create: `tests/test_trajectories.py`

**Interfaces:**
- Produces: `mirage.trajectories.Pose` (dataclass: `t, x, y, z, qw, qx, qy, qz`, all `float`), `mirage.trajectories.Trajectory` (base class with `.pose_at(t: float) -> Pose`), `mirage.trajectories.LoopTrajectory(radius_m: float, speed_mps: float)`, `mirage.trajectories.StraightLineTrajectory(speed_mps: float, heading_rad: float = 0.0)`, `mirage.trajectories.FigureEightTrajectory(scale_m: float, speed_mps: float)`, `mirage.trajectories.RandomWalkTrajectory(duration_s: float, bounds_m: tuple[float, float], seed: int, waypoint_interval_s: float = 2.0)`.

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "mirage"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "typer>=0.12",
    "httpx>=0.27",
    "pyyaml>=6.0",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[project.scripts]
mirage = "mirage.cli:app"

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
include = ["mirage*"]
```

- [ ] **Step 2: Create empty package files**

```bash
mkdir -p mirage tests
touch mirage/__init__.py tests/__init__.py
```

- [ ] **Step 3: Install the package in editable mode with dev dependencies**

```bash
pip install -e ".[dev]"
```

- [ ] **Step 4: Write the failing test for `Pose` and the `loop` trajectory**

```python
# tests/test_trajectories.py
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
```

- [ ] **Step 5: Run tests to verify they fail**

Run: `pytest tests/test_trajectories.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.trajectories'`

- [ ] **Step 6: Implement `mirage/trajectories.py`**

```python
# mirage/trajectories.py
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
    def __init__(self, speed_mps: float, heading_rad: float = 0.0):
        if speed_mps <= 0:
            raise ValueError("speed_mps must be positive")
        self.speed_mps = speed_mps
        self.heading_rad = heading_rad

    def _position_at(self, t: float) -> tuple[float, float, float]:
        d = self.speed_mps * t
        return (d * math.cos(self.heading_rad), d * math.sin(self.heading_rad), 0.0)


class FigureEightTrajectory(Trajectory):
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
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `pytest tests/test_trajectories.py -v`
Expected: PASS (9 tests)

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml mirage/__init__.py mirage/trajectories.py tests/__init__.py tests/test_trajectories.py
git commit -m "feat: add trajectory primitives (loop, straight_line, figure_eight, random_walk)"
```

---

### Task 2: Noise model + IMU derivation

**Files:**
- Create: `mirage/noise.py`
- Create: `tests/test_noise.py`

**Interfaces:**
- Consumes: `mirage.trajectories.Trajectory.pose_at(t: float) -> Pose` (Task 1)
- Produces: `mirage.noise.PoseSample` (dataclass: `t, x, y, z, qw, qx, qy, qz`), `mirage.noise.ImuSample` (dataclass: `t, ax, ay, az, gx, gy, gz`), `mirage.noise.generate_pose_samples(trajectory, duration_s: float, pose_hz: float, pose_std_m: float, rng: random.Random) -> list[PoseSample]`, `mirage.noise.generate_imu_samples(trajectory, duration_s: float, imu_hz: float, accel_std: float, gyro_std: float, rng: random.Random) -> list[ImuSample]`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_noise.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.noise'`

- [ ] **Step 3: Implement `mirage/noise.py`**

```python
# mirage/noise.py
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from mirage.trajectories import Trajectory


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


def _time_steps(duration_s: float, hz: float) -> list[float]:
    dt = 1.0 / hz
    # int(duration_s * hz), not round(duration_s / dt): rounding can emit a
    # sample past duration_s for non-exact durations (e.g. duration_s=1.06,
    # hz=10 would round up to a spurious t=1.1 sample). This also matches the
    # expected-count formula the integration tests use (Task 9).
    n = int(duration_s * hz) + 1
    return [i * dt for i in range(n)]


def generate_pose_samples(
    trajectory: Trajectory,
    duration_s: float,
    pose_hz: float,
    pose_std_m: float,
    rng: random.Random,
) -> list[PoseSample]:
    samples = []
    for t in _time_steps(duration_s, pose_hz):
        pose = trajectory.pose_at(t)
        samples.append(
            PoseSample(
                t=t,
                x=pose.x + rng.gauss(0.0, pose_std_m),
                y=pose.y + rng.gauss(0.0, pose_std_m),
                z=pose.z + rng.gauss(0.0, pose_std_m),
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
    """Shortest signed angular difference a - b, wrapped to [-pi, pi].

    Subtracting raw wrapped yaw values breaks down whenever heading crosses
    the +-pi boundary (e.g. every loop trajectory does) -- the raw difference
    jumps by ~2*pi even though the true angular rate is small and continuous.
    """
    return math.atan2(math.sin(a - b), math.cos(a - b))


def generate_imu_samples(
    trajectory: Trajectory,
    duration_s: float,
    imu_hz: float,
    accel_std: float,
    gyro_std: float,
    rng: random.Random,
) -> list[ImuSample]:
    eps = 1e-3
    samples = []
    for t in _time_steps(duration_s, imu_hz):
        if t - eps < 0.0:
            # Forward second difference at the lower boundary: centering the
            # stencil at t=0 would clamp t_prev to t itself (a zero-width
            # interval), producing a spurious huge acceleration on the very
            # first sample instead of the true near-zero value.
            p0 = trajectory.pose_at(t)
            p1 = trajectory.pose_at(t + eps)
            p2 = trajectory.pose_at(t + 2 * eps)
            ax = (p0.x - 2 * p1.x + p2.x) / (eps**2)
            ay = (p0.y - 2 * p1.y + p2.y) / (eps**2)
            az = (p0.z - 2 * p1.z + p2.z) / (eps**2)
            gz = _wrapped_angle_diff(_yaw(p1), _yaw(p0)) / eps
        else:
            p_prev = trajectory.pose_at(t - eps)
            p_curr = trajectory.pose_at(t)
            p_next = trajectory.pose_at(t + eps)

            ax = (p_next.x - 2 * p_curr.x + p_prev.x) / (eps**2)
            ay = (p_next.y - 2 * p_curr.y + p_prev.y) / (eps**2)
            az = (p_next.z - 2 * p_curr.z + p_prev.z) / (eps**2)

            gz = _wrapped_angle_diff(_yaw(p_next), _yaw(p_prev)) / (2 * eps)

        samples.append(
            ImuSample(
                t=t,
                ax=ax + rng.gauss(0.0, accel_std),
                ay=ay + rng.gauss(0.0, accel_std),
                az=az + rng.gauss(0.0, accel_std),
                gx=0.0 + rng.gauss(0.0, gyro_std),
                gy=0.0 + rng.gauss(0.0, gyro_std),
                gz=gz + rng.gauss(0.0, gyro_std),
            )
        )
    return samples
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_noise.py -v`
Expected: PASS (9 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/noise.py tests/test_noise.py
git commit -m "feat: add Gaussian noise model and IMU derivation from trajectory"
```

---

### Task 3: Fault events + data-level sensor dropout

**Files:**
- Create: `mirage/faults.py`
- Create: `tests/test_faults.py`

**Interfaces:**
- Produces: `mirage.faults.DATA_FAULT_TYPES = {"sensor_dropout"}`, `mirage.faults.DELIVERY_FAULT_TYPES = {"network_drop", "duplicate_batch", "out_of_order"}`, `mirage.faults.ALL_FAULT_TYPES`, `mirage.faults.FaultEvent` (dataclass: `t: float, type: str, duration_s: float = 0.0`; raises `ValueError` in `__post_init__` if `type` isn't in `ALL_FAULT_TYPES`), `mirage.faults.apply_sensor_dropout(samples: list, faults: list[FaultEvent]) -> list` — drops every other sample (by index within the fault window) whose `.t` falls within `[fault.t, fault.t + fault.duration_s)` for any `sensor_dropout` fault; samples outside all such windows are returned unchanged, in original order.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_faults.py
import pytest

from mirage.faults import FaultEvent, apply_sensor_dropout
from mirage.noise import PoseSample


def _sample(t: float) -> PoseSample:
    return PoseSample(t=t, x=0.0, y=0.0, z=0.0, qw=1.0, qx=0.0, qy=0.0, qz=0.0)


def test_fault_event_rejects_unknown_type():
    with pytest.raises(ValueError):
        FaultEvent(t=1.0, type="not_a_real_fault")


def test_fault_event_accepts_known_types():
    for fault_type in ("network_drop", "duplicate_batch", "out_of_order", "sensor_dropout"):
        FaultEvent(t=0.0, type=fault_type, duration_s=1.0)


def test_apply_sensor_dropout_drops_every_other_sample_in_window():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)]
    fault = FaultEvent(t=1.0, type="sensor_dropout", duration_s=4.0)  # covers t in [1,5)
    result = apply_sensor_dropout(samples, [fault])
    # t=1,2,3,4 are in-window (4 samples): keep index 0 (t=1), drop index 1 (t=2),
    # keep index 2 (t=3), drop index 3 (t=4). t=0,5,6 are outside the window, kept.
    result_ts = [s.t for s in result]
    assert result_ts == [0.0, 1.0, 3.0, 5.0, 6.0]


def test_apply_sensor_dropout_no_faults_returns_samples_unchanged():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0)]
    result = apply_sensor_dropout(samples, [])
    assert result == samples


def test_apply_sensor_dropout_ignores_delivery_fault_types():
    samples = [_sample(t) for t in (0.0, 1.0, 2.0, 3.0)]
    fault = FaultEvent(t=0.0, type="network_drop", duration_s=10.0)
    result = apply_sensor_dropout(samples, [fault])
    assert result == samples
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_faults.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.faults'`

- [ ] **Step 3: Implement `mirage/faults.py`**

```python
# mirage/faults.py
from __future__ import annotations

from dataclasses import dataclass

DATA_FAULT_TYPES = {"sensor_dropout"}
DELIVERY_FAULT_TYPES = {"network_drop", "duplicate_batch", "out_of_order"}
ALL_FAULT_TYPES = DATA_FAULT_TYPES | DELIVERY_FAULT_TYPES


@dataclass(frozen=True)
class FaultEvent:
    t: float
    type: str
    duration_s: float = 0.0

    def __post_init__(self) -> None:
        if self.type not in ALL_FAULT_TYPES:
            raise ValueError(
                f"Unknown fault type '{self.type}'; expected one of {sorted(ALL_FAULT_TYPES)}"
            )


def apply_sensor_dropout(samples: list, faults: list[FaultEvent]) -> list:
    dropout_faults = [f for f in faults if f.type == "sensor_dropout"]
    if not dropout_faults:
        return list(samples)

    result = []
    window_counts: dict[int, int] = {}
    for sample in samples:
        active_fault = next(
            (
                f
                for f in dropout_faults
                if f.t <= sample.t < f.t + f.duration_s
            ),
            None,
        )
        if active_fault is None:
            result.append(sample)
            continue
        key = id(active_fault)
        count = window_counts.get(key, 0)
        window_counts[key] = count + 1
        if count % 2 == 0:
            result.append(sample)
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_faults.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/faults.py tests/test_faults.py
git commit -m "feat: add fault event model and sensor-dropout data fault"
```

---

### Task 4: Batching

**Files:**
- Create: `mirage/batch.py`
- Create: `tests/test_batch.py`

**Interfaces:**
- Consumes: `mirage.noise.PoseSample`, `mirage.noise.ImuSample` (Task 2)
- Produces: `mirage.batch.Batch` (dataclass: `stream: str, batch_id: str, records: list[dict], t_min: float, t_max: float`), `mirage.batch.build_pose_batches(samples: list[PoseSample], batch_size: int = 50) -> list[Batch]`, `mirage.batch.build_imu_batches(samples: list[ImuSample], batch_size: int = 50) -> list[Batch]`. Each `Batch.records` entry is a plain `dict` with keys matching Balise's `PoseRecord`/`ImuRecord` field names exactly (`seq` is 0-indexed within its batch), ready to JSON-serialize as-is into the batch POST body.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_batch.py
import uuid

from mirage.batch import build_imu_batches, build_pose_batches
from mirage.noise import ImuSample, PoseSample


def _pose(t: float) -> PoseSample:
    return PoseSample(t=t, x=1.0, y=2.0, z=3.0, qw=1.0, qx=0.0, qy=0.0, qz=0.0)


def _imu(t: float) -> ImuSample:
    return ImuSample(t=t, ax=0.1, ay=0.2, az=0.3, gx=0.0, gy=0.0, gz=0.01)


def test_build_pose_batches_splits_by_batch_size():
    samples = [_pose(float(i)) for i in range(5)]
    batches = build_pose_batches(samples, batch_size=2)
    assert len(batches) == 3
    assert [len(b.records) for b in batches] == [2, 2, 1]


def test_build_pose_batches_record_fields_match_balise_schema():
    samples = [_pose(0.5)]
    batches = build_pose_batches(samples, batch_size=10)
    record = batches[0].records[0]
    assert record.keys() == {"seq", "t", "x", "y", "z", "qw", "qx", "qy", "qz"}
    assert record["seq"] == 0
    assert record["t"] == 0.5
    assert record["x"] == 1.0


def test_build_pose_batches_seq_is_zero_indexed_per_batch():
    samples = [_pose(float(i)) for i in range(4)]
    batches = build_pose_batches(samples, batch_size=2)
    assert [r["seq"] for r in batches[0].records] == [0, 1]
    assert [r["seq"] for r in batches[1].records] == [0, 1]


def test_build_pose_batches_sets_stream_and_t_range():
    samples = [_pose(float(i)) for i in range(3)]
    batches = build_pose_batches(samples, batch_size=10)
    assert batches[0].stream == "poses"
    assert batches[0].t_min == 0.0
    assert batches[0].t_max == 2.0


def test_build_pose_batches_assigns_unique_batch_ids():
    samples = [_pose(float(i)) for i in range(4)]
    batches = build_pose_batches(samples, batch_size=2)
    ids = {b.batch_id for b in batches}
    assert len(ids) == 2
    for batch_id in ids:
        uuid.UUID(batch_id)  # does not raise


def test_build_imu_batches_record_fields_match_balise_schema():
    samples = [_imu(0.5)]
    batches = build_imu_batches(samples, batch_size=10)
    record = batches[0].records[0]
    assert record.keys() == {"seq", "t", "ax", "ay", "az", "gx", "gy", "gz"}
    assert batches[0].stream == "imu"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_batch.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.batch'`

- [ ] **Step 3: Implement `mirage/batch.py`**

```python
# mirage/batch.py
from __future__ import annotations

import uuid
from dataclasses import dataclass

from mirage.noise import ImuSample, PoseSample


@dataclass(frozen=True)
class Batch:
    stream: str
    batch_id: str
    records: list[dict]
    t_min: float
    t_max: float


def _chunks(samples: list, batch_size: int) -> list[list]:
    return [samples[i : i + batch_size] for i in range(0, len(samples), batch_size)]


def build_pose_batches(samples: list[PoseSample], batch_size: int = 50) -> list[Batch]:
    batches = []
    for chunk in _chunks(samples, batch_size):
        records = [
            {
                "seq": seq,
                "t": s.t,
                "x": s.x,
                "y": s.y,
                "z": s.z,
                "qw": s.qw,
                "qx": s.qx,
                "qy": s.qy,
                "qz": s.qz,
            }
            for seq, s in enumerate(chunk)
        ]
        batches.append(
            Batch(
                stream="poses",
                batch_id=str(uuid.uuid4()),
                records=records,
                t_min=chunk[0].t,
                t_max=chunk[-1].t,
            )
        )
    return batches


def build_imu_batches(samples: list[ImuSample], batch_size: int = 50) -> list[Batch]:
    batches = []
    for chunk in _chunks(samples, batch_size):
        records = [
            {
                "seq": seq,
                "t": s.t,
                "ax": s.ax,
                "ay": s.ay,
                "az": s.az,
                "gx": s.gx,
                "gy": s.gy,
                "gz": s.gz,
            }
            for seq, s in enumerate(chunk)
        ]
        batches.append(
            Batch(
                stream="imu",
                batch_id=str(uuid.uuid4()),
                records=records,
                t_min=chunk[0].t,
                t_max=chunk[-1].t,
            )
        )
    return batches
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_batch.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/batch.py tests/test_batch.py
git commit -m "feat: add batching of pose/imu samples into Balise-shaped batches"
```

---

### Task 5: Delivery-level fault scheduling

**Files:**
- Create: `mirage/delivery.py`
- Create: `tests/test_delivery.py`

**Interfaces:**
- Consumes: `mirage.batch.Batch` (Task 4), `mirage.faults.FaultEvent`, `mirage.faults.DELIVERY_FAULT_TYPES` (Task 3)
- Produces: `mirage.delivery.DeliveryAction` (dataclass: `batch: Batch, simulate_failure_once: bool = False, duplicate: bool = False`), `mirage.delivery.FaultSchedule(faults: list[FaultEvent])` with methods `.network_drop_active(batch: Batch) -> bool`, `.duplicate_at(batch: Batch) -> bool`, `.out_of_order_at(batch: Batch) -> bool`, and `mirage.delivery.plan_delivery(batches: list[Batch], schedule: FaultSchedule) -> list[DeliveryAction]` — one `DeliveryAction` per input batch, in delivery order (order may differ from input order if an `out_of_order` fault applies), with `simulate_failure_once`/`duplicate` flags set per the matching faults.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_delivery.py
from mirage.batch import Batch
from mirage.delivery import FaultSchedule, plan_delivery
from mirage.faults import FaultEvent


def _batch(t_min: float, t_max: float, batch_id: str = "b") -> Batch:
    return Batch(stream="poses", batch_id=batch_id, records=[], t_min=t_min, t_max=t_max)


def test_network_drop_active_when_fault_window_overlaps_batch():
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=3.0)])
    assert schedule.network_drop_active(_batch(6.0, 7.0)) is True
    assert schedule.network_drop_active(_batch(0.0, 1.0)) is False


def test_network_drop_active_at_exact_boundary_overlap():
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=3.0)])
    # fault window is [5, 8]; a batch spanning [4, 5] touches the start.
    assert schedule.network_drop_active(_batch(4.0, 5.0)) is True


def test_duplicate_at_when_fault_time_falls_in_batch_range():
    schedule = FaultSchedule([FaultEvent(t=2.5, type="duplicate_batch")])
    assert schedule.duplicate_at(_batch(2.0, 3.0)) is True
    assert schedule.duplicate_at(_batch(4.0, 5.0)) is False


def test_out_of_order_at_when_fault_time_falls_in_batch_range():
    schedule = FaultSchedule([FaultEvent(t=1.5, type="out_of_order")])
    assert schedule.out_of_order_at(_batch(1.0, 2.0)) is True
    assert schedule.out_of_order_at(_batch(3.0, 4.0)) is False


def test_plan_delivery_with_no_faults_returns_one_action_per_batch_in_order():
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b")]
    actions = plan_delivery(batches, FaultSchedule([]))
    assert [a.batch.batch_id for a in actions] == ["a", "b"]
    assert all(not a.simulate_failure_once and not a.duplicate for a in actions)


def test_plan_delivery_marks_network_drop_batch_for_simulated_failure():
    batches = [_batch(0.0, 1.0, "a"), _batch(5.0, 6.0, "b")]
    schedule = FaultSchedule([FaultEvent(t=5.0, type="network_drop", duration_s=2.0)])
    actions = plan_delivery(batches, schedule)
    by_id = {a.batch.batch_id: a for a in actions}
    assert by_id["a"].simulate_failure_once is False
    assert by_id["b"].simulate_failure_once is True


def test_plan_delivery_marks_duplicate_batch():
    batches = [_batch(0.0, 1.0, "a")]
    schedule = FaultSchedule([FaultEvent(t=0.5, type="duplicate_batch")])
    actions = plan_delivery(batches, schedule)
    assert actions[0].duplicate is True


def test_plan_delivery_swaps_order_for_out_of_order_fault():
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b"), _batch(2.0, 3.0, "c")]
    schedule = FaultSchedule([FaultEvent(t=0.5, type="out_of_order")])
    actions = plan_delivery(batches, schedule)
    assert [a.batch.batch_id for a in actions] == ["b", "a", "c"]


def test_plan_delivery_adjacent_out_of_order_faults_do_not_cascade():
    # Fault at t=0.5 claims batch "a" (index 0); fault at t=1.5 claims batch
    # "b" (index 1) — both faults want to swap through "b", but a batch may
    # only participate in one swap, so the second claim is dropped rather
    # than cascading into a multi-position shuffle.
    batches = [_batch(0.0, 1.0, "a"), _batch(1.0, 2.0, "b"), _batch(2.0, 3.0, "c")]
    schedule = FaultSchedule(
        [
            FaultEvent(t=0.5, type="out_of_order"),
            FaultEvent(t=1.5, type="out_of_order"),
        ]
    )
    actions = plan_delivery(batches, schedule)
    assert [a.batch.batch_id for a in actions] == ["b", "a", "c"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_delivery.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.delivery'`

- [ ] **Step 3: Implement `mirage/delivery.py`**

```python
# mirage/delivery.py
from __future__ import annotations

from dataclasses import dataclass

from mirage.batch import Batch
from mirage.faults import FaultEvent


@dataclass
class DeliveryAction:
    batch: Batch
    simulate_failure_once: bool = False
    duplicate: bool = False


class FaultSchedule:
    def __init__(self, faults: list[FaultEvent]):
        self.faults = faults

    def network_drop_active(self, batch: Batch) -> bool:
        # Half-open fault window [f.t, f_end), consistent with sensor_dropout's
        # convention (Task 3) rather than an inclusive-both-ends window.
        for f in self.faults:
            if f.type != "network_drop":
                continue
            f_end = f.t + f.duration_s
            if batch.t_max >= f.t and batch.t_min < f_end:
                return True
        return False

    def duplicate_at(self, batch: Batch) -> bool:
        return any(
            f.type == "duplicate_batch" and batch.t_min <= f.t <= batch.t_max
            for f in self.faults
        )

    def out_of_order_at(self, batch: Batch) -> bool:
        return any(
            f.type == "out_of_order" and batch.t_min <= f.t <= batch.t_max
            for f in self.faults
        )


def plan_delivery(batches: list[Batch], schedule: FaultSchedule) -> list[DeliveryAction]:
    actions = [
        DeliveryAction(
            batch=b,
            simulate_failure_once=schedule.network_drop_active(b),
            duplicate=schedule.duplicate_at(b),
        )
        for b in batches
    ]
    # Decide which positions swap *before* mutating anything: computing this
    # from the original `batches` list (rather than iterating `actions` while
    # swapping it in place) avoids a single fault cascading into repeated
    # swaps of the same element. `swapped` additionally guards against two
    # *adjacent* out_of_order faults both claiming the same batch — each
    # batch participates in at most one swap, so adjacent faults never
    # cascade into a multi-position shuffle.
    swap_indices = [
        i
        for i, b in enumerate(batches)
        if schedule.out_of_order_at(b) and i + 1 < len(batches)
    ]
    swapped: set[int] = set()
    for i in swap_indices:
        if i in swapped or i + 1 in swapped:
            continue
        actions[i], actions[i + 1] = actions[i + 1], actions[i]
        swapped.update({i, i + 1})
    return actions
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_delivery.py -v`
Expected: PASS (9 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/delivery.py tests/test_delivery.py
git commit -m "feat: add delivery-level fault scheduling (network drop, duplicate, reorder)"
```

---

### Task 6: Scenario YAML loading

**Files:**
- Create: `mirage/scenario.py`
- Create: `tests/test_scenario.py`

**Interfaces:**
- Consumes: `mirage.trajectories.{LoopTrajectory, StraightLineTrajectory, FigureEightTrajectory, RandomWalkTrajectory}` (Task 1), `mirage.faults.FaultEvent` (Task 3)
- Produces: `mirage.scenario.ScenarioError(ValueError)`, `mirage.scenario.NoiseConfig` (dataclass: `pose_std_m: float = 0.0, imu_accel_std: float = 0.0, imu_gyro_std: float = 0.0`), `mirage.scenario.SensorConfig` (dataclass: `pose_hz: float, imu_hz: float, noise: NoiseConfig = NoiseConfig()`), `mirage.scenario.Scenario` (dataclass: `name: str, duration_s: float, trajectory: Trajectory, sensors: SensorConfig, faults: list[FaultEvent]`), `mirage.scenario.load_scenario(path: str) -> Scenario`.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_scenario.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.scenario'`

- [ ] **Step 3: Implement `mirage/scenario.py`**

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_scenario.py -v`
Expected: PASS (8 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/scenario.py tests/test_scenario.py
git commit -m "feat: add scenario YAML loading"
```

---

### Task 7: Generic ingest client

**Files:**
- Create: `mirage/client.py`
- Create: `tests/test_client.py`

**Interfaces:**
- Consumes: `mirage.batch.Batch` (Task 4)
- Produces: `mirage.client.DeliveryError(Exception)`, `mirage.client.IngestClient(base_url: str, api_key: str | None = None, http_client: httpx.Client | None = None)` with methods `.create_run(platform: str, source_type: Literal["real", "sim"], config_json: dict | None = None, git_commit: str | None = None) -> int`, `.end_run(run_id: int) -> None`, `.send_batch(run_id: int, batch: Batch, *, simulate_failure_once: bool = False, max_retries: int = 5, retry_backoff_s: float = 0.5) -> None`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_client.py
import json

import httpx
import pytest

from mirage.batch import Batch
from mirage.client import DeliveryError, IngestClient


def _batch(batch_id: str = "11111111-1111-1111-1111-111111111111") -> Batch:
    return Batch(
        stream="poses",
        batch_id=batch_id,
        records=[{"seq": 0, "t": 0.0, "x": 1.0, "y": 2.0, "z": 3.0, "qw": 1.0, "qx": 0.0, "qy": 0.0, "qz": 0.0}],
        t_min=0.0,
        t_max=0.0,
    )


def test_create_run_posts_expected_payload_and_returns_id():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": 42})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    run_id = client.create_run(platform="mirage-sim", source_type="sim", config_json={"scenario": "loop"})

    assert run_id == 42
    assert captured["method"] == "POST"
    assert captured["url"] == "http://target.example/runs"
    assert captured["body"] == {
        "platform": "mirage-sim",
        "source_type": "sim",
        "config_json": {"scenario": "loop"},
        "git_commit": None,
    }


def test_create_run_sends_api_key_header_when_configured():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["api_key_header"] = request.headers.get("X-API-Key")
        return httpx.Response(201, json={"id": 1})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", api_key="secret123", http_client=http_client)

    client.create_run(platform="p", source_type="sim")

    assert captured["api_key_header"] == "secret123"


def test_create_run_omits_api_key_header_when_not_configured():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["has_header"] = "X-API-Key" in request.headers
        return httpx.Response(201, json={"id": 1})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    client.create_run(platform="p", source_type="sim")

    assert captured["has_header"] is False


def test_end_run_patches_mark_ended():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": 7})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    client.end_run(7)

    assert captured["method"] == "PATCH"
    assert captured["url"] == "http://target.example/runs/7"
    assert captured["body"] == {"mark_ended": True}


def test_send_batch_posts_to_correct_stream_url():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(202)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    client.send_batch(run_id=5, batch=_batch())

    assert captured["url"] == "http://target.example/runs/5/poses"
    assert captured["body"]["batch_id"] == "11111111-1111-1111-1111-111111111111"
    assert captured["body"]["records"][0]["x"] == 1.0


def test_send_batch_with_simulated_failure_retries_and_succeeds():
    call_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        return httpx.Response(202)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    # simulate_failure_once causes send_batch's *first* attempt to fail internally
    # before hitting the transport, then retry for real — exercising retry logic
    # without needing a flaky transport.
    client.send_batch(run_id=5, batch=_batch(), simulate_failure_once=True, retry_backoff_s=0.0)

    assert call_count["n"] == 1  # transport only called once — the simulated failure never reaches it


def test_send_batch_raises_delivery_error_after_exhausting_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    with pytest.raises(DeliveryError):
        client.send_batch(run_id=5, batch=_batch(), max_retries=2, retry_backoff_s=0.0)


def test_send_batch_duplicate_resend_uses_unchanged_batch_id():
    seen_batch_ids = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_batch_ids.append(json.loads(request.content)["batch_id"])
        return httpx.Response(202)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)

    batch = _batch(batch_id="22222222-2222-2222-2222-222222222222")
    client.send_batch(run_id=5, batch=batch)
    client.send_batch(run_id=5, batch=batch)  # simulates a "duplicate" resend

    assert seen_batch_ids == ["22222222-2222-2222-2222-222222222222"] * 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.client'`

- [ ] **Step 3: Implement `mirage/client.py`**

```python
# mirage/client.py
from __future__ import annotations

import time
from typing import Literal

import httpx

from mirage.batch import Batch


class DeliveryError(Exception):
    pass


class IngestClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._http = http_client or httpx.Client()

    def _headers(self) -> dict:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def create_run(
        self,
        platform: str,
        source_type: Literal["real", "sim"],
        config_json: dict | None = None,
        git_commit: str | None = None,
    ) -> int:
        resp = self._http.post(
            f"{self.base_url}/runs",
            json={
                "platform": platform,
                "source_type": source_type,
                "config_json": config_json,
                "git_commit": git_commit,
            },
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()["id"]

    def end_run(self, run_id: int) -> None:
        resp = self._http.patch(
            f"{self.base_url}/runs/{run_id}",
            json={"mark_ended": True},
            headers=self._headers(),
        )
        resp.raise_for_status()

    def send_batch(
        self,
        run_id: int,
        batch: Batch,
        *,
        simulate_failure_once: bool = False,
        max_retries: int = 5,
        retry_backoff_s: float = 0.5,
    ) -> None:
        payload = {"batch_id": batch.batch_id, "records": batch.records}
        url = f"{self.base_url}/runs/{run_id}/{batch.stream}"
        failure_simulated = False
        attempt = 0
        while True:
            attempt += 1
            try:
                if simulate_failure_once and not failure_simulated:
                    failure_simulated = True
                    raise httpx.TransportError("simulated network drop")
                resp = self._http.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                if attempt > max_retries:
                    raise DeliveryError(
                        f"Failed to deliver batch {batch.batch_id} for stream "
                        f"{batch.stream} after {max_retries} retries"
                    ) from e
                time.sleep(retry_backoff_s)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_client.py -v`
Expected: PASS (8 tests)

- [ ] **Step 5: Commit**

```bash
git add mirage/client.py tests/test_client.py
git commit -m "feat: add generic ingest client with retry and idempotent resend support"
```

---

### Task 8: CLI

**Files:**
- Create: `mirage/cli.py`
- Create: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything from Tasks 1–7.
- Produces: `mirage.cli.app` (Typer app), `mirage.cli.execute_scenario(scenario: Scenario, client: IngestClient, rng: random.Random | None = None, platform: str = "mirage-sim") -> dict` — runs the full pipeline given an already-loaded `Scenario` and an already-constructed `IngestClient`, returns a summary dict `{"run_id": int, "poses_sent": int, "imu_sent": int}`. `rng` defaults to a fresh `random.Random()` for real runs; tests pass a seeded one for determinism. Separated from the Typer command itself so the pipeline logic is testable without going through Typer's CLI-invocation machinery.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_cli.py
import json
import random

import httpx
import pytest
from typer.testing import CliRunner

from mirage.cli import app, execute_scenario
from mirage.client import IngestClient
from mirage.scenario import load_scenario

SIMPLE_SCENARIO = """
name: smoke-test
duration_s: 1.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 10
"""


def _make_client_against_fake_backend():
    requests = []
    next_run_id = {"value": 100}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url), request.content))
        if request.method == "POST" and str(request.url).endswith("/runs"):
            return httpx.Response(201, json={"id": next_run_id["value"]})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": next_run_id["value"]})
        return httpx.Response(202)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    return client, requests


def test_execute_scenario_creates_run_sends_batches_and_ends_run(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)
    scenario = load_scenario(str(path))
    client, requests = _make_client_against_fake_backend()

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    assert summary["run_id"] == 100
    assert summary["poses_sent"] == 11  # 1.0s @ 10hz inclusive of t=0 and t=1.0
    assert summary["imu_sent"] == 11

    methods = [m for m, _, _ in requests]
    assert methods[0] == "POST"  # create run
    assert methods[-1] == "PATCH"  # end run
    pose_posts = [u for m, u, _ in requests if m == "POST" and u.endswith("/poses")]
    imu_posts = [u for m, u, _ in requests if m == "POST" and u.endswith("/imu")]
    assert len(pose_posts) == 1  # 11 records fit in one default-size batch
    assert len(imu_posts) == 1


def test_cli_run_command_invokes_pipeline(tmp_path, monkeypatch):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)

    created = {}

    def fake_client_factory(base_url, api_key):
        client, requests = _make_client_against_fake_backend()
        created["requests"] = requests
        return client

    monkeypatch.setattr("mirage.cli._build_client", fake_client_factory)

    runner = CliRunner()
    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])

    assert result.exit_code == 0
    assert "Run 100 complete" in result.stdout
    assert len(created["requests"]) > 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'mirage.cli'`

- [ ] **Step 3: Implement `mirage/cli.py`**

```python
# mirage/cli.py
from __future__ import annotations

import random

import typer

from mirage.batch import build_imu_batches, build_pose_batches
from mirage.client import IngestClient
from mirage.delivery import FaultSchedule, plan_delivery
from mirage.faults import apply_sensor_dropout
from mirage.noise import generate_imu_samples, generate_pose_samples
from mirage.scenario import Scenario, load_scenario

app = typer.Typer()


# Typer collapses a single-command app into "no subcommand name needed" mode
# (so `mirage scenario.yaml --target ...` would work but `mirage run
# scenario.yaml --target ...` would not — "run" gets swallowed as the
# scenario_path argument instead of being recognized as a subcommand).
# Registering any callback forces Typer to keep `run` as a real subcommand,
# matching the documented CLI contract (`mirage run scenario.yaml --target
# <url>`, MIRAGE_OVERVIEW.md).
@app.callback()
def callback() -> None:
    """Mirage: synthetic sensor-stream generator."""


def _build_client(base_url: str, api_key: str | None) -> IngestClient:
    return IngestClient(base_url=base_url, api_key=api_key)


def execute_scenario(
    scenario: Scenario,
    client: IngestClient,
    rng: random.Random | None = None,
    platform: str = "mirage-sim",
) -> dict:
    rng = rng or random.Random()
    noise = scenario.sensors.noise

    pose_samples = generate_pose_samples(
        scenario.trajectory, scenario.duration_s, scenario.sensors.pose_hz, noise.pose_std_m, rng
    )
    imu_samples = generate_imu_samples(
        scenario.trajectory,
        scenario.duration_s,
        scenario.sensors.imu_hz,
        noise.imu_accel_std,
        noise.imu_gyro_std,
        rng,
    )

    pose_samples = apply_sensor_dropout(pose_samples, scenario.faults)
    imu_samples = apply_sensor_dropout(imu_samples, scenario.faults)

    pose_batches = build_pose_batches(pose_samples)
    imu_batches = build_imu_batches(imu_samples)

    schedule = FaultSchedule(scenario.faults)
    pose_actions = plan_delivery(pose_batches, schedule)
    imu_actions = plan_delivery(imu_batches, schedule)

    run_id = client.create_run(
        platform=platform, source_type="sim", config_json={"scenario": scenario.name}
    )

    sent = {"poses": 0, "imu": 0}
    for stream_name, actions in (("poses", pose_actions), ("imu", imu_actions)):
        for action in actions:
            client.send_batch(
                run_id, action.batch, simulate_failure_once=action.simulate_failure_once
            )
            sent[stream_name] += len(action.batch.records)
            if action.duplicate:
                client.send_batch(run_id, action.batch)

    client.end_run(run_id)

    return {"run_id": run_id, "poses_sent": sent["poses"], "imu_sent": sent["imu"]}


@app.command()
def run(
    scenario_path: str = typer.Argument(..., help="Path to a scenario YAML file"),
    target: str = typer.Option(..., "--target", help="Base URL of the ingest backend"),
    api_key: str | None = typer.Option(None, "--api-key", help="Optional API key for the target"),
) -> None:
    scenario = load_scenario(scenario_path)
    client = _build_client(target, api_key)
    summary = execute_scenario(scenario, client)
    typer.echo(
        f"Run {summary['run_id']} complete: "
        f"{summary['poses_sent']} pose records, {summary['imu_sent']} imu records sent."
    )


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_cli.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Run the full test suite**

Run: `pytest -v`
Expected: PASS (all tests across all modules)

- [ ] **Step 6: Commit**

```bash
git add mirage/cli.py tests/test_cli.py
git commit -m "feat: add mirage CLI wiring scenario -> generation -> faults -> delivery"
```

---

### Task 9: Live integration test against Balise

**Files:**
- Create: `tests/test_integration.py`
- Create: `tests/fixtures/network_drop_scenario.yaml`
- Create: `tests/fixtures/duplicate_batch_scenario.yaml`

**Interfaces:**
- Consumes: `mirage.cli.execute_scenario`, `mirage.client.IngestClient`, `mirage.scenario.load_scenario` (all prior tasks). Requires a running Balise instance reachable at `MIRAGE_TEST_BALISE_URL`, and — since Balise's auth commit (726a222) now requires `X-API-Key` on every route except `/health` — an `MIRAGE_TEST_BALISE_API_KEY` env var (falls back to Balise's dev default, `balise-dev-key`, if unset, matching a local `docker compose up` with no `.env` override).

- [ ] **Step 1: Write the fault scenario fixtures**

```yaml
# tests/fixtures/network_drop_scenario.yaml
name: integration-network-drop
duration_s: 5.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 20
  imu_hz: 20
faults:
  - t: 2.0
    type: network_drop
    duration_s: 1.0
```

```yaml
# tests/fixtures/duplicate_batch_scenario.yaml
name: integration-duplicate-batch
duration_s: 5.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 20
  imu_hz: 20
faults:
  - t: 2.0
    type: duplicate_batch
```

- [ ] **Step 2: Write the failing integration tests**

```python
# tests/test_integration.py
import os
import random

import httpx
import pytest

from mirage.cli import execute_scenario
from mirage.client import IngestClient
from mirage.scenario import load_scenario

BALISE_URL = os.environ.get("MIRAGE_TEST_BALISE_URL")
BALISE_API_KEY = os.environ.get("MIRAGE_TEST_BALISE_API_KEY", "balise-dev-key")

pytestmark = pytest.mark.skipif(
    not BALISE_URL, reason="set MIRAGE_TEST_BALISE_URL to a running Balise instance to run these"
)


def _fixture_path(name: str) -> str:
    return os.path.join(os.path.dirname(__file__), "fixtures", name)


def test_network_drop_scenario_delivers_complete_data():
    scenario = load_scenario(_fixture_path("network_drop_scenario.yaml"))
    client = IngestClient(base_url=BALISE_URL, api_key=BALISE_API_KEY)

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    expected_count = int(scenario.duration_s * scenario.sensors.pose_hz) + 1
    assert summary["poses_sent"] == expected_count

    resp = httpx.get(
        f"{BALISE_URL}/runs/{summary['run_id']}/poses", headers={"X-API-Key": BALISE_API_KEY}
    )
    resp.raise_for_status()
    rows = resp.json()
    assert len(rows) == expected_count
    ts = sorted(r["t"] for r in rows)
    assert ts == sorted(set(ts))  # no duplicate t values landed


def test_duplicate_batch_scenario_produces_no_extra_rows():
    scenario = load_scenario(_fixture_path("duplicate_batch_scenario.yaml"))
    client = IngestClient(base_url=BALISE_URL, api_key=BALISE_API_KEY)

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    expected_count = int(scenario.duration_s * scenario.sensors.pose_hz) + 1

    resp = httpx.get(
        f"{BALISE_URL}/runs/{summary['run_id']}/poses", headers={"X-API-Key": BALISE_API_KEY}
    )
    resp.raise_for_status()
    rows = resp.json()
    # The duplicate resend must be a no-op: row count matches the unique
    # record count, not double.
    assert len(rows) == expected_count
```

- [ ] **Step 3: Start a local Balise instance**

From the Balise repo (`~/projects/balise`):

```bash
docker compose up -d
source .venv/bin/activate
alembic upgrade head
uvicorn app.main:app --port 8000 &
```

No `.env` override needed for a local smoke test — Balise's `API_KEY` setting defaults to `balise-dev-key` (`app/config.py`, also `docker-compose.yml`'s `API_KEY: ${API_KEY:-balise-dev-key}`), matching this task's `MIRAGE_TEST_BALISE_API_KEY` default.

- [ ] **Step 4: Run the integration tests against it**

Run: `MIRAGE_TEST_BALISE_URL=http://localhost:8000 pytest tests/test_integration.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Run the full test suite one final time**

Run: `MIRAGE_TEST_BALISE_URL=http://localhost:8000 pytest -v`
Expected: PASS (all tests, unit + integration)

- [ ] **Step 6: Commit**

```bash
git add tests/test_integration.py tests/fixtures/
git commit -m "test: add live integration tests against Balise for network-drop and duplicate-batch faults"
```

---

## Self-Review Notes

- **Spec coverage**: every Phase A component from `MIRAGE_OVERVIEW.md` has a task — scenario config (Task 6), trajectory generator (Task 1), noise model (Task 2), fault injector (Tasks 3 + 5), generic ingest client (Task 7), CLI (Task 8), and the integration test called out in the overview's roadmap step 7 (Task 9).
- **Field names**: verified directly against Balise's live `app/schemas.py` (`PoseRecord`, `ImuRecord`, `RunCreate`, `RunUpdate`) rather than assumed from the overview doc — caught that ending a run is `PATCH {"mark_ended": true}`, not a bare `ended_at` timestamp.
- **Type consistency**: `Batch`, `FaultEvent`, `PoseSample`/`ImuSample`, and `DeliveryAction` are each defined exactly once and only ever imported downstream, so signatures can't drift between tasks.
- **Bug caught in review**: Task 5's original `plan_delivery` mutated `actions` in place while iterating it with `enumerate`, which would cascade a single `out_of_order` fault into two swaps instead of one (traced through `test_plan_delivery_swaps_order_for_out_of_order_fault` by hand: `[a,b,c]` would incorrectly become `[b,c,a]` instead of `[b,a,c]`). Fixed by computing swap indices from the original, unmutated `batches` list before applying any swaps to `actions`.
- **Bug caught in second review pass, fixed**: Task 6's original `load_scenario` only wrapped the *top-level* required-field lookups (`name`, `duration_s`, `sensors`, `trajectory`) in the `KeyError → ScenarioError` conversion. Nested required fields — trajectory-type-specific params (`radius_m`, `speed_mps`, `bounds_m`, `seed`, ...) read inside `_build_trajectory`, and `sensors_raw["pose_hz"]`/`["imu_hz"]` — were read outside that block, so a scenario missing one of them raised a bare `KeyError` instead of the documented `ScenarioError`, breaking `load_scenario`'s error contract and surfacing a raw traceback to CLI users. Fixed by moving trajectory/sensor/fault construction inside the same `try` block. Covered by `test_load_scenario_missing_trajectory_param_raises` and `test_load_scenario_missing_sensor_field_raises`.
- **Edge case caught in second review pass, fixed**: Task 5's `plan_delivery` swap logic, even after the first fix, could still cascade if two *adjacent* batches each had their own `out_of_order` fault — e.g. faults claiming index 0 and index 1 would swap `(0,1)` then `(1,2)`, moving one batch two positions instead of the intended one-position swaps. Fixed by tracking already-swapped positions and skipping any swap that would touch a batch a second time, so each batch participates in at most one swap regardless of how many adjacent faults claim it. Covered by `test_plan_delivery_adjacent_out_of_order_faults_do_not_cascade`.
- **Design tradeoffs reviewed and accepted, not changed**: (1) `generate_pose_samples` (Task 2) perturbs position (x/y/z) but not orientation — consistent with the overview's "simple Gaussian, no bias/drift" scope for v1; orientation noise is deferred, not forgotten. (2) `IngestClient` (Task 7) only retries `send_batch`; `create_run`/`end_run` have no retry logic, since the overview scopes fault injection to batch delivery specifically, not run-lifecycle calls. Both are intentional Phase A scope limits, not bugs.
- **Interfaces/implementation mismatches caught in third review pass, fixed**: two task "Interfaces" contracts had drifted from their own Step 3 implementations — an agentic worker following the Interfaces line strictly would have built the wrong thing. (1) Task 7's `send_batch` Interfaces line documented `retry_backoff_s: float = 0.0`, but the implementation defaults it to `0.5`; a real (unseeded) run would silently sleep 0.5s between retries even though the documented contract implied no delay. (2) Task 8's `execute_scenario` Interfaces line omitted the `rng: random.Random | None = None` parameter entirely, even though the implementation, and Task 8's own tests, depend on it for determinism. Both Interfaces lines now match their implementations exactly. Also brought `SensorConfig`'s Interfaces line in line with the rest of the doc's convention of showing field defaults (`noise: NoiseConfig = NoiseConfig()`).
- **Test-count error caught in fourth review pass, fixed**: Task 1's Step 7 claimed `Expected: PASS (10 tests)`, but the Step 4 test block only defines 9 `def test_` functions (verified by grep against every task, not by eye — all other tasks' stated counts were exact). Following the plan literally, an agentic worker seeing 9 pass instead of 10 could wrongly assume a test failed to collect. Corrected to 9.
- **Clarification added, no code change**: `network_drop` (Task 5/7) is implemented as each batch overlapping the fault window independently failing its first send attempt and retrying — not a literal socket-level connectivity cut with one buffer-and-flush recovery, despite `MIRAGE_OVERVIEW.md`'s narrative framing ("the client loses connectivity for a window, then must recover and deliver the backlog"). The observable outcome is equivalent (all data for the window eventually lands, verified by Task 9's integration test), so this isn't a bug — just noted in Global Constraints so a future reader doesn't expect real network-partition semantics from the plan alone.
- **Real bug caught by actually executing the plan's own code (fourth review pass), fixed**: all prior passes were read-through review; this pass extracted every code block into a real scratch package and ran the actual test suite. 51 of 52 unit tests passed on the first try, but `test_cli_run_command_invokes_pipeline` (Task 8) failed with `SystemExit(2)` / "Got unexpected extra argument(s)". Root cause: `typer.Typer()` silently collapses to single-command mode when only one `@app.command()` is registered, so `mirage run scenario.yaml --target <url>` — the exact syntax documented in `MIRAGE_OVERVIEW.md` and this plan's own Global Constraints — does not work as written; Typer treats `"run"` as the value of the `scenario_path` argument instead of a subcommand name, and rejects the real path as an unexpected extra argument. Confirmed via the real installed console-script entry point too (`mirage run ... --target ...` failed identically outside the test harness). Fixed by registering an empty `@app.callback()`, which forces Typer to keep `run` as an explicit subcommand; re-ran the full suite after the fix — 51 passed, 2 skipped (integration tests, no live Balise available), and the real CLI now parses correctly and proceeds to actual execution. This is exactly the class of bug read-through review is bad at catching (it requires knowing a specific third-party library's collapsing behavior, not just reading the code), which is why this pass moved to execution-based verification.
- **Fifth review pass — real (non-mocked) HTTP end-to-end checks, no new code bugs, one characteristic documented**: went further than Task 9's own MockTransport-based unit tests by standing up a real `ThreadingTCPServer` implementing the ingest contract (with genuine idempotent batch storage) and driving the actual extracted `mirage` CLI against it over real sockets. (1) A scenario combining all four fault types at once (`sensor_dropout` + `network_drop` + `out_of_order` + `duplicate_batch`, forced into 2 batches per stream via a 61-sample run) produced exactly the expected server-observed behavior: the out-of-order swap correctly reordered delivery, the duplicate_batch fault correctly caused the *newly-first* batch to be resent twice with an unchanged `batch_id`, the server's idempotent dedup correctly collapsed the resend to one stored copy, `network_drop` stayed invisible at the wire level (as already documented above — confirmed empirically now), and `sensor_dropout` correctly reduced 61 samples to 59 per stream. (2) A server that returns 500 twice per batch before succeeding confirmed `send_batch`'s retry loop works correctly over real sockets and real timing (3 attempts per batch, ~2.1s elapsed matching 2×0.5s backoff × 2 streams — also empirically validating the `retry_backoff_s=0.5` default corrected in the second review pass). (3) A server that always 500s confirmed `DeliveryError` is raised cleanly after exhausting retries (6 attempts = 1 + `max_retries=5`), but also surfaced that **`end_run` is never called when delivery permanently fails** — the run stays un-ended on the server with no failure marker, and the CLI's own exit code/exception message is the only signal anything went wrong. This isn't a bug to fix: marking a partial run as cleanly "ended" would misrepresent it, and adding a "failed" status would mean extending Balise's ingest contract, which Global Constraints explicitly rules out ("Any Balise-specific coupling: integration is contract-only"). Documented here so whoever operates Mirage against a real Balise instance knows a crashed run needs to be identified by the CLI's own failure output, not by querying run state.
- **Sixth review pass — Balise auth staleness + independent Codex cross-check, fixed**: Balise's own auth commit (`726a222`, after this plan's first five passes) now requires `X-API-Key` on every route except `/health`; `MIRAGE_OVERVIEW.md`'s Generic Ingest Client section and Task 9's integration test both still assumed Balise had no auth. Fixed: `IngestClient` construction in Task 9's tests now passes `api_key` (new `MIRAGE_TEST_BALISE_API_KEY` env var, defaulting to Balise's own dev default `balise-dev-key`), and the raw `httpx.get` calls in that same task now send `X-API-Key`. A follow-up, independent read-only review by Codex against both repos' current code (not just this doc) surfaced further real bugs the first five passes missed, all fixed in this pass: (1) `_time_steps` (Task 2) used `round(duration_s / dt)`, which can emit a sample past `duration_s` for non-exact durations and disagreed with Task 9's own `int(duration_s * hz) + 1` expected-count formula — changed to match that formula exactly. (2) `generate_imu_samples` (Task 2) centered its finite-difference stencil at `t=0` by clamping `t_prev` to `t` itself, producing a spurious huge first-sample acceleration instead of ~0 — fixed with a forward second-difference at the lower boundary. (3) Same function subtracted raw wrapped yaw values to get gyro rate, which spikes hugely whenever heading crosses the +-pi boundary — true of every `loop` trajectory — fixed with a wrapped-angle-difference helper. Both (2) and (3) are covered by new regression tests. (4) `network_drop_active` (Task 5) used an inclusive-both-ends window, inconsistent with `sensor_dropout`'s half-open `[t, t+duration_s)` convention (Task 3) — aligned to half-open; verified this doesn't change either of Task 5's existing boundary-test outcomes. (5) `load_scenario` (Task 6) only wrapped `KeyError`, so an empty YAML file (`raw` is `None`), a non-mapping section, or an unknown fault type (a bare `ValueError` from `FaultEvent`) would all leak past its documented "always raises `ScenarioError`" contract — widened the except clause and added two regression tests. (6) `IngestClient.create_run`'s `source_type` was typed as plain `str`; Balise's actual schema restricts it to `Literal["real", "sim"]` and rejects anything else with 422 — tightened the type to match. (7) The CLI's `--api-key` option was annotated `str` with a `None` default, contradicting its own type — corrected to `str | None`. Two findings reviewed and explicitly not changed: Codex noted overlapping `sensor_dropout` windows only advance the first matching fault's counter (order-dependent, undocumented) and that the mocked `RunOut` response fixtures in Task 7's tests are incomplete shapes — both are real but low-severity (an unusual scenario shape in the first case; no runtime impact in the second, since the client only ever reads `resp.json()["id"]`), so left as-is rather than adding scope for edge cases Phase A doesn't need.
