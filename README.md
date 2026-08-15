# Mirage

Mirage generates synthetic pose/IMU data from config-driven scenarios and streams it into any backend implementing Balise's idempotent-batch-ingest HTTP contract. Full design rationale: [`MIRAGE_OVERVIEW.md`](./MIRAGE_OVERVIEW.md).

## Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
mirage run scenarios/network-flaky-loop.yaml --target http://localhost:8000 --api-key balise-dev-key
```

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

## Running the tests

```bash
pytest -v                                              # unit tests
MIRAGE_TEST_BALISE_URL=http://localhost:8000 pytest -v # + live integration tests
```
