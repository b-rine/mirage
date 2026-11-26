# Mirage

Scenario-driven synthetic pose/IMU generator for any backend that speaks Balise's idempotent-batch ingest contract

## Overview

Mirage reads a YAML scenario that defines a trajectory, sensor rates, noise, and
faults, then sends synthetic pose and IMU batches to the target over HTTP. See
[`MIRAGE_OVERVIEW.md`](./MIRAGE_OVERVIEW.md) for the design rationale.

### Scope

Mirage is a generator and CLI with one run per invocation and no service or
database. See “Relationship to the portfolio spec” in
[`MIRAGE_OVERVIEW.md`](./MIRAGE_OVERVIEW.md) and the audit in
[`docs/GAP_AUDIT.md`](./docs/GAP_AUDIT.md).

## Tech stack

- Python 3.12+
- Typer for the CLI
- HTTPX for HTTP ingest
- PyYAML for scenario parsing
- uv for dependency management
- pytest for tests

## Getting started

### Running locally

Install Python 3.12+ and uv, and have a compatible ingest backend running.
From the repository root, install dependencies and run a bundled scenario.
Replace the target URL and API key placeholders with your backend details.
Omit `--api-key` if your backend accepts unauthenticated requests.

```bash
uv sync --locked --extra dev
uv run --no-sync mirage run scenarios/network-flaky-loop.yaml --target '<backend-url>' --api-key '<your-key>'
```

## Usage

Run any scenario YAML by passing its path to the CLI.

```text
mirage run <scenario.yaml> --target <backend-url> [--api-key <your-key>] [--seed <integer>]
```

Set `--seed` or a top-level `seed` in the scenario to make sensor noise
reproducible. The CLI flag takes precedence. If both are omitted, Mirage
initializes the sensor noise generator from system entropy.

### Scenario library

`scenarios/` has a few named, reusable regression scenarios:

```bash
mirage scenarios list
mirage scenarios show sharp-maneuver
```

- `network-flaky-loop` — delivery faults (network drops, a duplicate batch) on a loop trajectory
- `long-duration-stress` — a long bounded random walk exercising sustained batch volume
- `sharp-maneuver` — a tight, fast loop for kinematic stress testing

Write your own scenario YAML and point `mirage run` at it directly — no need to add it to `scenarios/`.

### Scenario format

```yaml
name: my-scenario
seed: 1234 # optional; omit for a non-reproducible run
duration_s: 60
trajectory: # loop | straight_line | figure_eight | random_walk
  type: loop
  radius_m: 8
  speed_mps: 1.5
sensors:
  pose_hz: 30
  imu_hz: 200
  noise: # all optional, default 0
    pose_std_m: 0.02
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - { t: 10, type: network_drop, duration_s: 5 } # first send of each affected batch fails, then retries
  - { t: 20, type: duplicate_batch } # resend with an unchanged batch_id
  - { t: 30, type: out_of_order } # swap with the next batch
  - { t: 40, type: late_delivery } # defer the batch to the end of its stream
  - { t: 50, type: sensor_dropout, duration_s: 3 } # thin samples inside the window
  - { t: 55, type: noise_spike, duration_s: 2, magnitude: 0.5 } # extra noise std, added to the base
```

`network_drop`, `sensor_dropout`, and `noise_spike` span a window and require a
positive `duration_s`. `noise_spike` also requires a positive `magnitude`. The
other faults are scheduled at a single time `t`. Mirage rejects invalid numeric
values, such as non-finite values and negative fault times, while loading the
scenario. The CLI reports the error without a traceback.

## Configuration

- `MIRAGE_TEST_BALISE_URL`
- `MIRAGE_TEST_BALISE_API_KEY`

## Testing

### Running the tests

Run the same test command as CI after installing the development dependencies.

```bash
uv run --no-sync pytest -q
```

Set `MIRAGE_TEST_BALISE_URL` to enable live integration tests against a running
Balise instance. The live tests also read `MIRAGE_TEST_BALISE_API_KEY`.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
