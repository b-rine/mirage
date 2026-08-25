# Mirage — Synthetic Sensor-Stream Generator

## What This Is

Mirage generates synthetic pose/IMU (and, later, camera) data from config-driven scenarios and streams it into any backend that implements a documented idempotent-batch-ingest HTTP contract — Balise today, potentially other telemetry backends later. A scenario is a YAML file describing a trajectory, sensor rates, noise characteristics, and a timeline of injected faults (network drops, duplicate resends, out-of-order and late delivery, sensor dropout, noise spikes). Running a scenario produces one run's worth of data and pushes it through the target's ingest API exactly the way a real Jetson would.

Two phases, split because they have genuinely different scope and dependencies:

- **Phase A** — trajectory + noise + fault-injection engine. No GPU, no rendering. Build this now.
- **Phase B** — Isaac Sim integration for photorealistic rendering and per-frame ground truth, enabling real VIO accuracy validation. GPU-dependent, built later on top of Phase A's concepts.

## Status (as of 2026-08-25)

Phase A is done, including the scenario-library stretch goal (`network-flaky-loop`, `long-duration-stress`, `sharp-maneuver` in `scenarios/`). Open items:
- Phase B (Isaac Sim) is intentionally not started — GPU-dependent, sequenced later.

Closed since the last update (see [`docs/GAP_AUDIT.md`](./docs/GAP_AUDIT.md)):
- The env-gated live integration tests have now been run end-to-end against a real Balise instance (129 passed, including all three live tests; they skip cleanly without `MIRAGE_TEST_BALISE_URL`). No drift found between Mirage's client and Balise's actual contract.
- All four documented fault families are now implemented — `noise_spike` and `late_delivery` closed the two half-missing ones.
- Scenarios are reproducible (`seed:` / `--seed`), and `config_json` now records the full scenario rather than just its name.
- Bad scenario input reports a clean error instead of a traceback, and out-of-range values are rejected at load.
- **The generic ingest contract is now implemented twice** — Balise and [`phare`](https://github.com/b-rine/phare) (Go) — and this suite passes unchanged against both. Building the second implementation surfaced two gaps in the contract section (the undocumented read-back route this suite itself depends on, and the `id`-vs-`run_id` field name), both now fixed there.

## Relationship to the portfolio spec

`autonomy-infra-projects.md` § 2 describes Mirage as a *simulation orchestration service* — a scenario registry, a `jobs` table, a Postgres-backed queue, a worker with a wall-clock watchdog, and a results API. **That design is superseded by this document.** Mirage is a generator and CLI: one run per invocation, loop the CLI for volume, no service, no database, no queue. The trade is deliberate — it keeps Mirage narrow and composable (see "Prior Art & Design Lessons" on `evo`) rather than turning it into a platform, and it leaves multi-agent orchestration to Escadrille where that decision belongs. Reviving the service would be a new phase and a new product decision, not a gap to be filled.

## Why This Matters

You can't easily pressure-test Balise (or, later, Étiquette/Escadrille) without a lot of real capture time on real hardware, and real VIO runs have no ground truth to measure accuracy against unless you deliberately engineer a reference (e.g. a loop-closure walk). Mirage solves both: it can generate as many synthetic runs as you want, on demand, including specific hard cases (a network drop at a precise moment, a scripted near-collision) that are awkward or risky to reproduce physically — and, once Phase B exists, it can produce ground-truth-labeled synthetic camera data to actually score VIO accuracy rather than eyeball it.

This space has real prior art — TartanAir, NVIDIA Isaac Sim/Replicator, `evo`, Toxiproxy, and commercial scenario-simulation products like Applied Intuition and Foretellix all occupy pieces of this problem. Mirage isn't trying to out-render or out-scale any of them. Its edge is being purpose-built to speak your own stack's actual ingest contract — none of those tools know what an `ingest_batches` ledger or a `batch_id`/`seq` idempotency scheme is — while staying decoupled enough from any one vendor or backend that it doesn't inherit their failure modes (see "Prior Art & Design Lessons" below).

## Core Components

### 1. Scenario Config
A YAML file is the unit of work: trajectory type and parameters, sensor rates, noise standard deviations, an optional `seed` (without which sensor noise is drawn from system entropy and the run does not reproduce), and a timeline of fault-injection events. Values are validated at load — a non-positive rate or duration, a non-finite number, or a windowed fault with no duration is rejected with a clean error rather than crashing mid-run or silently producing an empty run. Scenarios are reusable, diffable, and nameable — the intent is to build up a small library of known-tricky cases (`network-flaky-loop`, `long-duration-stress`) the way a regression-test suite would, not to hand-tune one-off runs.

### 2. Trajectory Generator
A small library of named parametric primitives — `loop`, `straight_line`, `figure_eight`, `random_walk` (bounded) — each taking a few parameters (radius, speed, bounds, seed) and producing a closed-form `pose(t)`. Closed-form math makes ground truth exact and the primitives easy to unit-test, without needing a full path planner.

### 3. Noise Model
IMU is derived by differentiating the trajectory (position → velocity → acceleration, orientation → angular rate), then i.i.d. Gaussian noise is added to both pose and IMU samples, with standard deviation configurable per scenario. No bias/drift modeling in v1 — that's real IMU behavior but adds real complexity, and Phase A isn't validating VIO accuracy (that's Phase B's job, with real ground truth to check against).

### 4. Fault Injector
Schedules faults at specific times in the scenario timeline and applies them during delivery:
- **Network drops** — every batch whose time range overlaps the fault window fails its first send attempt and then recovers on retry. This is N independent single-retries, one per affected batch, not a literal socket-level connectivity cut with a single buffer-and-flush; the observable outcome (all data for the window eventually lands, with unchanged `batch_id`s) is the same.
- **Duplicate batch resends** — a batch already sent gets resent with the same `batch_id`, exercising the idempotency guarantee directly.
- **Out-of-order / late delivery** — `out_of_order` swaps a batch with its neighbour, so batches arrive with `t` out of chronological order. `late_delivery` defers a batch to the end of its stream's send sequence, so it arrives after every batch generated later than it. Both are ordinal rather than wall-clock: the engine sends as fast as the network allows, so there is no clock to be late against.
- **Sensor noise/dropout spikes** — `sensor_dropout` thins samples inside its window; `noise_spike` adds its `magnitude` to the scenario's noise standard deviation for the window's duration. The spike is *added* to the base noise rather than multiplying it, so it still bites in a scenario configured with zero base noise. Both are independent of any network fault.

### 5. Generic Ingest Client
Mirage owns its own client implementing retry-on-failure buffering and resend-with-unchanged-`batch_id` — this is *not* an import of Balise's code. It targets a configurable base URL with an optional API-key header (Balise now requires this on every route except `/health`, so this isn't optional in practice against Balise itself — it's kept as an optional client parameter because a future target might not require one), and it implements nothing more than the documented contract below. Any backend satisfying that contract is a valid Mirage target, Balise or otherwise.

### 6. CLI
```
mirage run scenario.yaml --target http://balise-host:8000 [--api-key ...] [--seed N]
```
One command: creates the run (`POST /runs`, `source_type=sim`, `config_json` capturing the whole scenario — trajectory type and params, sensor rates, noise config, fault timeline, and effective seed, so a stored run is reproducible from the record alone), streams pose+IMU batches through the client (faults applied as scheduled), marks `ended_at` (`PATCH /runs/{id}`), and prints a summary (records sent per stream, which faults actually triggered, and whether anything went unrecovered). Bad input — an unreadable or malformed scenario, an out-of-range value, an unreachable target, a delivery that exhausts its retries — exits non-zero with a one-line message, never a traceback. A run whose delivery fails permanently is left un-ended on the target *by design* (marking it cleanly ended would misrepresent it, and a failure status would extend the ingest contract), so the error message names its `run_id`.

## The Generic Ingest Contract

This is the one thing Mirage is coupled to, and it's coupled to a documented shape, not to Balise's code:

```
POST   /runs                     → {platform, source_type, config_json, git_commit}
                                 ← 201 {"id": <int>, ...}   ← the run id is the `id` field
PATCH  /runs/{id}                → {mark_ended: true}       ← mark ended_at
                                 ← 200

POST   /runs/{id}/{stream}       → {batch_id, records: [{seq, t, ...fields}, ...]}
                                 ← 202 {"status": "accepted"} for a new batch_id
                                 ← 202 {"status": "duplicate"} for one already seen
                                     idempotent: resending the same batch_id is a no-op

GET    /runs/{id}/{stream}       ← 200 [{id, run_id, t, ...fields}, ...] ordered by t
                                     read-back; needed to verify a delivery landed
```

Every route takes an optional `X-API-Key` header (required by Balise, optional
in the client because a future target might not want one). `GET /health` is
outside it.

Three details are called out explicitly because a second implementation of this
contract got each of them wrong from the prose alone, and Mirage's own
conformance suite caught it:

- **The run id comes back as `id`, not `run_id`.** `IngestClient.create_run`
  reads `resp.json()["id"]`. The arrow above used to read `→ run_id`, which
  describes the *value* and reads like the *field name*.
- **`GET /runs/{id}/{stream}` is part of the contract, not an extra.**
  `tests/test_integration.py` proves the idempotency guarantee by reading the
  stream back and counting rows — a target that implements only the three POST/
  PATCH routes cannot pass Mirage's conformance suite, however correct its
  ingest is. Rows come back ordered by ascending `t`.
- **A duplicate batch is a success, not a conflict.** Both outcomes are `202`
  with the same body shape; only `status` differs. Returning `409` for a
  duplicate would break the client's blind-resend-on-retry behaviour, which is
  the entire point of the `batch_id`.

Balise already implements this exactly, because Balise designed it for itself first. Mirage adopts it rather than inventing a competing one. A future Mirage target only needs to speak this contract — no Mirage-specific code, no schema knowledge beyond "batched, timestamped, idempotent."

The contract has now actually been implemented twice: by Balise (Python/FastAPI/SQLAlchemy on Postgres+TimescaleDB) and by [`phare`](https://github.com/b-rine/phare) (Go/net-http/pgx on plain Postgres). Mirage's suite passes unchanged against both, which is the only real evidence that this document describes a contract rather than one service's implementation.

## Streams (Phase A)

`poses` and `imu` only. `frame_meta` needs real image bytes (no rendering yet), and `ttc_estimates`/`fpga_metrics` are outputs of a real detector or real hardware — fabricating plausible-looking values for either without either backing thing would be guesswork dressed up as data. Phase A stays honest about what it can actually simulate.

## Data Flow

```
scenario.yaml
     │
     ▼
Trajectory generator ──► pose(t)
     │
     ▼
Noise model + fault injector
     │
     ▼
Generic ingest client (buffer + retry, idempotent resend)
     │
     ▼
POST /runs/{id}/{poses,imu}   (target: Balise or any compatible backend)
     │
     ▼
Target stores + serves it like any real run
```

## Stack

- **Language**: Python 3.11+ — matches the actual convention for simulation/data-generation tooling (Isaac Sim's own scripting API is Python-only, which Phase B depends on directly), not just consistency with Balise.
- **CLI**: Typer or Click
- **HTTP client**: httpx
- **Config**: PyYAML
- **Trajectory math**: stdlib `math` — the primitives are closed-form scalar functions, so numpy would add a dependency without buying anything
- **Tests**: pytest

No GPU, no new infrastructure — Phase A is a pip-installable CLI tool.

## Non-Goals for v1 (Phase A)

Naming these explicitly so scope doesn't quietly creep, same as Balise's own overview does:
- Rendering / photorealistic frames — Phase B
- `ttc_estimates` / `fpga_metrics` generation — no honest way to fake without a real detector or real hardware behind them
- Multi-agent / concurrent-run orchestration — one run per CLI invocation; loop the CLI for volume; true concurrency is Escadrille's problem later
- IMU bias/drift modeling — simple Gaussian noise only
- Any Balise-specific coupling — integration is contract-only
- VIO accuracy scoring — Mirage produces data; scoring against ground truth is Phase B + a tool like `evo`, not reimplemented here

## How This Connects to Balise, Étiquette, Escadrille

- **Balise**: the first and primary target of the generic ingest contract. `runs.source_type=sim` already exists in Balise's schema for exactly this — no Balise changes needed.
- **Étiquette**: not touched by Phase A (no frames generated). Once Phase B exists, its rendered frames — with known ground-truth labels — could exercise Étiquette's labeling pipeline with synthetic data that has a known-correct answer, useful for validating the labeling tool itself.
- **Escadrille**: multi-agent/concurrent-run orchestration is explicitly deferred to Escadrille's own design. Mirage stays single-run-per-invocation by design so it doesn't preempt decisions that belong to a project that doesn't exist yet.

## Suggested Build Order / Roadmap

**Phase A — Trajectory, noise, faults, generic client (build now, no GPU)**
1. Trajectory primitives (`loop`, `straight_line`, `figure_eight`, `random_walk`) with closed-form `pose(t)`, unit-tested against expected values.
2. Noise model: differentiate trajectory for IMU, add configurable Gaussian noise to pose and IMU samples.
3. Scenario YAML schema + loader.
4. Generic ingest client: batched send, retry-on-failure buffering, resend-with-unchanged-`batch_id`, configurable target URL, optional API-key header.
5. Fault injector: schedule and apply network drops, duplicate resends, out-of-order and late delivery, noise spikes and sensor dropout.
6. CLI: `mirage run scenario.yaml --target <url>` — full run lifecycle, summary output.
7. Test: unit tests for trajectory/noise/fault-scheduling in isolation; integration tests against a live Balise instance confirming a duplicate-batch scenario produces zero extra rows and a network-drop scenario produces complete data after recovery.

**Phase B — Isaac Sim integration (later, GPU-dependent)**
8. Author a USD scene; script a trajectory through it via Isaac Sim's Python API.
9. Use Replicator to capture RGB frames plus per-frame ground-truth pose.
10. Derive IMU from ground truth plus noise (or Isaac Sim's own IMU simulation).
11. Upload frames to object storage; push pose/imu/frame_meta through the same generic contract Phase A already established.
12. Validate against a real VIO run: feed Mirage's declared ground truth and the VIO output into `evo` to compute ATE/RPE.

## Stretch

- A small library of named, reusable "hard case" scenarios (`network-flaky-loop`, `long-duration-stress`, `near-collision`) — a lightweight, stack-specific analogue of what TartanAir is for VIO benchmarking generally, but targeted at your own pipeline's actual failure modes instead of a fixed public dataset.
- IMU bias/drift modeling for more realistic long-duration runs.
- Multi-agent concurrent scenarios, once Escadrille's design calls for it.

## Prior Art & Design Lessons

Real tools already occupy pieces of this problem space; Mirage's design deliberately borrows from what works and avoids what doesn't:

- **TartanAir** (CMU) and **Isaac Sim/Replicator** (NVIDIA) — the closest analogues to Phase B: simulation-generated, pixel-accurate ground truth for VIO/SLAM. Confirms the Phase B approach; not something a solo project should try to out-render or out-scale.
- **AirSim / Colosseum** — historically the standard tool for exactly this kind of sensor simulation, now fully dead (Microsoft discontinued AirSim in 2022–2023; the community fork Colosseum was itself archived in mid-2026). The lesson: don't build Phase A's core dependency on any single vendor's ecosystem — it already has none, by design.
- **`evo`** — a narrow, composable Python tool that does one job (score a trajectory against ground truth) and interoperates via open formats. The natural pairing for Phase B's output, and a model for keeping Mirage itself narrowly scoped rather than becoming a platform.
- **Toxiproxy** (Shopify) — a generic, protocol-level fault-injection proxy, not robotics-specific. Direct inspiration for the fault-injector's design: faults are a generic delivery-layer concern, not something that needs to know about sensor semantics.
- **Applied Intuition / Foretellix** — commercial scenario-based AV simulation platforms; validate that "scenario-driven synthetic pressure-testing for an autonomy stack" is a real product category. Their scenario tooling is proprietary and platform-locked, which is the specific thing Mirage's plain-YAML, contract-only design avoids.

## Context

Second of the four autonomy-infra projects (Balise → Mirage → Étiquette → Escadrille). Designed to be usable standalone against any backend implementing the generic ingest contract — not hard-coupled to Balise's code — the same philosophy Balise itself established by leaving `source_type=sim` as a generic door rather than a Mirage-specific special case. Phase A needs no GPU and can start immediately, in parallel with Balise's own remaining phases; Phase B depends on Isaac Sim and a capable NVIDIA GPU and is intentionally sequenced later.
