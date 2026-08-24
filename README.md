# Mirage

Mirage generates synthetic pose/IMU data from config-driven scenarios and streams it into any backend implementing Balise's idempotent-batch-ingest HTTP contract. Full design rationale: [`MIRAGE_OVERVIEW.md`](./MIRAGE_OVERVIEW.md).

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.lock -e ".[dev]"    # reproducible install; what CI uses
mirage run scenarios/network-flaky-loop.yaml --target http://localhost:8000 --api-key balise-dev-key
```

Add `--seed N` for a reproducible run — without a seed (either `--seed` or a
top-level `seed:` in the scenario) the sensor noise is drawn from system
entropy and the same scenario produces different data every time.

## Scenario library

`scenarios/` has a few named, reusable regression scenarios:

```bash
mirage scenarios list
mirage scenarios show sharp-maneuver
```

- `network-flaky-loop` — delivery faults (network drops, a duplicate batch) on a loop trajectory
- `long-duration-stress` — a long bounded random walk exercising sustained batch volume
- `sharp-maneuver` — a tight, fast loop for kinematic stress testing

Write your own scenario YAML and point `mirage run` at it directly — no need to add it to `scenarios/`.

## Scenario format

```yaml
name: my-scenario
seed: 1234                 # optional; omit for a non-reproducible run
duration_s: 60
trajectory:                # loop | straight_line | figure_eight | random_walk
  type: loop
  radius_m: 8
  speed_mps: 1.5
sensors:
  pose_hz: 30
  imu_hz: 200
  noise:                   # all optional, default 0
    pose_std_m: 0.02
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - {t: 10, type: network_drop, duration_s: 5}    # first send of each affected batch fails, then retries
  - {t: 20, type: duplicate_batch}                # resend with an unchanged batch_id
  - {t: 30, type: out_of_order}                   # swap the batch with its neighbour
  - {t: 40, type: late_delivery}                  # defer the batch to the end of its stream
  - {t: 50, type: sensor_dropout, duration_s: 3}  # thin samples inside the window
  - {t: 55, type: noise_spike, duration_s: 2, magnitude: 0.5}  # extra noise std, added to the base
```

`network_drop`, `sensor_dropout` and `noise_spike` span a window and need a
positive `duration_s`; `noise_spike` also needs a positive `magnitude`. The
rest fire at a single instant `t`. Out-of-range or non-finite values are
rejected when the file loads, with a one-line error rather than a traceback.

## Running the tests

```bash
pytest -v                                              # unit tests
MIRAGE_TEST_BALISE_URL=http://localhost:8000 pytest -v # + live integration tests
```

The live tests also read `MIRAGE_TEST_BALISE_API_KEY` (default `balise-dev-key`).

## Scope

Mirage is a generator and a CLI — one run per invocation, no service, no
database. See [`MIRAGE_OVERVIEW.md`](./MIRAGE_OVERVIEW.md) ("Relationship to
the portfolio spec") for why, and [`docs/GAP_AUDIT.md`](./docs/GAP_AUDIT.md)
for the audit that settled it.
