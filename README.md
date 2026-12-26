# Mirage

Mirage generates synthetic pose and IMU data from a YAML scenario, adds faults such as dropped
and duplicated batches, and sends it to a telemetry API over HTTP.

[network-flaky-loop](scenarios/network-flaky-loop.yaml) follows a circle for 180 seconds.
Three simulated network drops make 74 batches fail on their first attempt, and one duplicate fault
resends a pose batch and an IMU batch. Mirage printed this on a run against Balise.

```text
Run 5 complete: 5401 pose records, 36001 imu records sent; faults triggered: duplicate_batch x1, network_drop x3; no unrecovered errors.
```

## Related projects

```mermaid
flowchart LR
    scenario["Scenario YAML<br/>path, sensors, faults"] --> mirage["<b>Mirage</b><br/>sends, retries, duplicates;<br/>tests count stored rows"]
    mirage -->|"same HTTP contract"| balise["<b>Balise</b><br/>Python, FastAPI"]
    mirage -->|"same HTTP contract"| phare["<b>Phare</b><br/>Go, net/http"]
    balise --> tsdb[("TimescaleDB")]
    phare --> pg[("PostgreSQL")]
```

Each run targets one backend; only the URL and API key change.

| Repo | What it is |
|---|---|
| [balise](https://github.com/b-rine/balise) | Telemetry ingest and query API in Python, on TimescaleDB. Start here. |
| **mirage** | Generates synthetic runs with faults, and holds the [ingest contract](docs/INGEST_CONTRACT.md). |
| [phare](https://github.com/b-rine/phare) | A second implementation of the contract in Go, on plain PostgreSQL. |

## Quick start

Install Python 3.12 or later and uv. Start one backend. Run the matching command from the Mirage root.
The run takes about a minute and prints nothing until it finishes.

```bash
uv sync --locked --extra dev
uv run --no-sync mirage scenarios list

# Balise
uv run --no-sync mirage run scenarios/network-flaky-loop.yaml --target http://127.0.0.1:8000 --api-key balise-dev-key

# Phare
uv run --no-sync mirage run scenarios/network-flaky-loop.yaml --target http://127.0.0.1:8090 --api-key phare-dev-key
```

## Faults

Each entry in `faults` needs a `type` and a non-negative time `t` in seconds.
Window durations and spike magnitudes must be positive.

| Type | Extra fields | Effect |
|---|---|---|
| `network_drop` | `duration_s` | The first attempt for each affected batch fails in the client before anything is sent. Mirage retries. |
| `duplicate_batch` | — | Send the batch again with the same ID. |
| `out_of_order` | — | Swap the batch with the next one if available. |
| `late_delivery` | — | Send the batch at the end of its stream. |
| `sensor_dropout` | `duration_s` | Drop every other sample in the window. |
| `noise_spike` | `duration_s`, `magnitude` | Add the magnitude to each noise standard deviation. |

## Scenario format

Use a [bundled scenario](scenarios/network-flaky-loop.yaml) or pass your own YAML path.
Set `name`, positive `duration_s`, `trajectory` and `sensors`. The `faults` list is optional.

| `trajectory.type` | Required parameters | Optional parameters (defaults) |
|---|---|---|
| `loop` | `radius_m`, `speed_mps` | — |
| `straight_line` | `speed_mps` | `heading_rad` (0) |
| `figure_eight` | `scale_m`, `speed_mps` | — |
| `random_walk` | `bounds_m: [width, height]`, integer `seed` | `waypoint_interval_s` (2) |

Under `sensors`, set positive `pose_hz` and `imu_hz`. Under `sensors.noise`,
`pose_std_m`, `imu_accel_std` and `imu_gyro_std` each default to zero.
For repeatable noise, set a top-level integer `seed`. The `--seed` flag overrides
it. The random walk uses its own seed. It now follows a uniform cubic B-spline,
so the same seed produces a different path than in earlier versions.

## Limits

Mirage generates poses and IMU samples only, not camera frames or other sensors.
It holds the run in memory and sends it without real-time pacing.
Each sensor is limited to 10 million samples per run, which already needs several GB of memory.
The planar IMU reports body-frame acceleration and omits gravity, bias and drift. See [Design](docs/DESIGN.md).

## Testing

Run `uv run --no-sync pytest -q` for offline tests with `MIRAGE_TEST_BALISE_URL` unset.
For live tests, use either backend’s URL and key.

```bash
MIRAGE_TEST_BALISE_URL=http://127.0.0.1:8000 MIRAGE_TEST_BALISE_API_KEY=balise-dev-key \
  uv run --no-sync pytest -q tests/test_integration.py
```

Three live Mirage tests (duplicate resend, retry after a simulated client-side drop, late delivery) pass unchanged against Balise and Phare. They send poses and IMU and read back poses only.

Tested on 2026-12-24 with Mirage `0331657`, Balise `a860eed` (TimescaleDB on PostgreSQL 16)
and Phare `97ee6a7` (PostgreSQL 19).

[MIT license](LICENSE)
