# Mirage Gap Audit — 2026-08-22

Audit of the Mirage repo (24 commits, `main` @ `f01f6fc`) against its own
`MIRAGE_OVERVIEW.md`, its `README.md`, and the portfolio spec
`/home/brian/projects/autonomy-infra-projects.md` § 2.

---

## Part 1 — Reconciliation: two documents describe two different projects

### The disagreement

| | `MIRAGE_OVERVIEW.md` (repo spec) | `autonomy-infra-projects.md` § 2 (portfolio spec) |
|---|---|---|
| Subtitle | "Synthetic Sensor-Stream Generator" | "Simulation **Orchestration Service**" |
| Unit of work | one `mirage run scenario.yaml` CLI invocation | a `job` row submitted to a service |
| Persistence | none (stateless CLI) | Postgres: `scenarios(...)`, `jobs(id, scenario_id, overrides_json, status, balise_run_id, timeout_s, started_at, finished_at)` |
| Execution | in-process, synchronous | Postgres-backed queue + a worker that pulls queued jobs |
| Timeouts | none | worker wall-clock watchdog (`jobs.timeout_s`), explicitly **separate** from the scenario's own `max_duration_s` |
| API | none | `POST /scenarios`, `POST /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/results`, `GET /jobs?scenario_id=&guidance_mode=` |
| Sweeps | none | Milestone 3: same scenario across N seeds/noise configs, aggregated |

### Verdict: **never built, and never deliberately re-scoped away.**

Evidence, in order of weight:

1. **No document in this repo ever mentions the service layer at all** — not to
   build it, not to defer it, not to reject it. `grep -rn -i
   "orchestrat\|job queue\|jobs table\|balise_run_id\|watchdog\|results api\|
   scenario registry\|milestone 3\|batch sweep\|sweep"` over every `.md` in the
   repo returns exactly three hits, all of them the *same* narrow point:
   `MIRAGE_OVERVIEW.md:106`, `MIRAGE_OVERVIEW.md:115`, and
   `docs/superpowers/plans/2026-08-13-mirage-phase-a-core-engine.md:20`.

2. **Those three hits are about a different thing.** They say
   "Multi-agent / **concurrent-run** orchestration — one run per CLI
   invocation; loop the CLI for volume; **true concurrency** is Escadrille's
   problem later" and "multi-agent/concurrent-run orchestration is explicitly
   deferred to Escadrille". That non-goal rules out *running many episodes at
   once*; it does not rule out a queue, a `jobs` table, a worker, a watchdog,
   or a results API. Indeed a single-worker Postgres-backed queue — which is
   precisely what the portfolio spec asks for ("don't reach for
   Kafka/RabbitMQ... it's not the point") — is *compatible* with "one run at a
   time". The portfolio spec's own stretch goal is "parallel workers", i.e. it
   also treats concurrency as the separable, optional part.

3. **A deliberate re-scope would have left a trace, and there is none.**
   `MIRAGE_OVERVIEW.md` has an explicit, itemised "Non-Goals for v1 (Phase A)"
   section written for exactly this purpose ("Naming these explicitly so scope
   doesn't quietly creep, same as Balise's own overview does"). It names six
   non-goals — rendering, `ttc_estimates`/`fpga_metrics`, concurrent-run
   orchestration, IMU bias/drift, Balise-specific coupling, VIO scoring. The
   service layer is not among them. Its two-phase split (A = trajectory/noise/
   faults, B = Isaac Sim) has no phase that would ever contain the service.

4. **The overview was authored fresh, not edited down.** `git show 6870f0f`
   (the first commit, "docs: add project overview") added
   `MIRAGE_OVERVIEW.md` in one shot at 147 lines. `git diff 6870f0f --
   MIRAGE_OVERVIEW.md` shows only two subsequent changes in 24 commits: the
   Status block (`f01f6fc`) and an auth-staleness sentence. Nothing about a
   service was ever written and then removed. The overview simply re-framed
   the project around the engine and never addressed the service layer's
   existence either way.

5. **`mirage/batch.py` is not Milestone 3.** Despite the name, it has nothing
   to do with batch sweeps. It is `build_pose_batches` / `build_imu_batches` —
   chunking a flat list of samples into 50-record *ingest* batches for
   `POST /runs/{id}/{stream}`. It is the "batch" of "idempotent batch ingest",
   not the "batch" of "batch submission". No sweep logic exists anywhere.

6. **The portfolio spec pre-authorised dropping only Milestone 3, not the
   service.** Its own Timeline Load Check says: "if it's not holding up in
   practice, drop Mirage's milestone 3 (batch sweeps) to a stretch goal rather
   than cutting the service outright; a thin Mirage still unblocks Escadrille's
   simulated agents later". So even the escape hatch the spec offers keeps the
   service and cuts the sweeps — the opposite of what happened.

**Conclusion:** the orchestration service is a genuine, unacknowledged gap, and
the largest one in the repo. It is pure Python + Postgres — no GPU, no
hardware, no paid service, and Balise's Postgres/FastAPI/Alembic house style is
already established next door to copy from. What Phase A actually built is the
portfolio spec's **Milestone 1** ("Manual scenario runner (script, not
service) — validate the sim harness itself works end to end") — a good and
complete Milestone 1, but Milestones 2 and 3 are absent.

**What is correctly out of scope and must stay out:** Phase B / Isaac Sim
(GPU-blocked, explicitly sequenced later, so the worker's "job" is a Mirage
scenario, not an Isaac Sim subprocess); parallel workers (portfolio spec's own
stretch, and the overview's Escadrille non-goal); `guidance_mode` /
`terminal-guidance` semantics, which presuppose a guidance algorithm that does
not exist in this stack yet — the `GET /jobs?...` filter should filter on
something Mirage actually has.

### Finding R1 — orchestration service layer entirely absent

- **Promised by:** `autonomy-infra-projects.md` § 2, "Scope" (job submission
  API, worker, results API), "Data Model" (`scenarios`/`jobs` tables),
  "Architecture" (Postgres-backed queue, wall-clock watchdog), "API Surface"
  (5 endpoints), "Milestones" 2–3.
- **Code location that fails to deliver:** the entire `mirage/` package. There
  is no `mirage/api/`, no `models.py`, no `migrations/`, no worker, no
  `jobs`/`scenarios` table, no `balise_run_id` anywhere in the repo. There is
  no FastAPI, SQLAlchemy, alembic, asyncpg, or pydantic-settings dependency in
  `pyproject.toml` (deps are exactly `typer`, `httpx`, `pyyaml`).
- **Severity:** High (largest gap in the repo).
- **Proposed fix:** build the service layer as a new `mirage/service/`
  subpackage alongside — not replacing — the existing CLI/engine, which becomes
  the thing the worker calls. Scenario registry + `jobs` table + Postgres
  `FOR UPDATE SKIP LOCKED` queue + single worker with a wall-clock watchdog
  distinct from the scenario's `duration_s` + the five documented endpoints +
  batch sweeps (`POST /jobs` accepting a sweep of N seeds/noise overrides,
  `GET /jobs?scenario_id=` aggregating across them). Balise house style:
  FastAPI, async SQLAlchemy 2.0 `Mapped[...]`, numbered Alembic revisions with
  real `downgrade()`, pydantic-settings, `X-API-Key` auth, pytest +
  httpx `ASGITransport`. Write a plan doc and get it reviewed before coding.

---

## Part 2 — Live integration tests (overview Status open item)

`MIRAGE_OVERVIEW.md:15` — "Live integration tests against a real Balise
instance exist (`MIRAGE_TEST_BALISE_URL=... pytest`) but are opt-in/env-gated —
confirm they've actually been run end-to-end recently".

**Closed.** Ran against a real Balise instance (uvicorn on 127.0.0.1:8097,
scratch Postgres database `mirage_live` migrated to alembic `0004`):

```
MIRAGE_TEST_BALISE_URL=http://127.0.0.1:8097 MIRAGE_TEST_BALISE_API_KEY=mirage-live-key pytest -v
69 passed in 4.25s
tests/test_integration.py::test_network_drop_scenario_delivers_complete_data PASSED
tests/test_integration.py::test_duplicate_batch_scenario_produces_no_extra_rows PASSED
```

(Same file with the env var unset: `2 skipped` — confirming the two tests were
genuinely executed, not silently skipped.)

**No contract drift found.** Specifically checked and confirmed compatible:
`POST /runs` payload shape and `Literal["real","sim"]` `source_type`;
`PATCH /runs/{id}` with `{"mark_ended": true}`; `POST /runs/{id}/{poses,imu}`
record field names against Balise's `PoseRecord`/`ImuRecord`; `X-API-Key` on
every route; and Mirage's per-batch `seq` numbering restarting at 0 in each
batch, which matches `BALISE_OVERVIEW.md:32`'s definition of `seq` as "position
within that batch" (this *looked* like drift and is not).

---

## Part 3 — Ordinary gap audit

### Finding A1 — `mirage run` prints a Python traceback for every bad input

- **Promised by:** `MIRAGE_OVERVIEW.md:49` — the CLI "prints a summary
  (records sent per stream, faults triggered, any unrecovered errors)";
  `mirage/scenario.py`'s own `ScenarioError` contract, whose entire purpose is
  a clean error. `docs/superpowers/plans/2026-08-13-...md` even has a fix log
  entry for making nested field errors raise `ScenarioError` instead of
  "surfacing a raw traceback to CLI users" — the wrapping was fixed, but
  nothing ever *caught* it.
- **Code location:** `mirage/cli.py` `run()` calls `load_scenario(scenario_path)`
  and `execute_scenario(...)` with no exception handling; `mirage/cli.py`
  `scenarios_show()` likewise (while `scenarios_list()` *does* handle it —
  inconsistent). `mirage/scenario.py:70` opens the file outside the `try`, so
  a missing file raises a bare `FileNotFoundError`.
- **Observed:** all four of these print a rich traceback and a bare exception:
  missing file → `FileNotFoundError`; malformed YAML → `ScenarioError`;
  missing required field → `ScenarioError`; unreachable `--target` →
  `httpx.ConnectError`. `mirage scenarios show <broken>` → `ScenarioError`.
- **Severity:** High (it is the primary user-facing surface).
- **Proposed fix:** wrap `FileNotFoundError` as `ScenarioError` in
  `load_scenario`; catch `ScenarioError` and `DeliveryError`/`httpx.HTTPError`
  in `run()` and `scenarios_show()`, print a one-line message and
  `raise typer.Exit(code=1)`.

### Finding A2 — no scenario validation: nonsense scenarios crash or silently produce empty runs

- **Promised by:** `MIRAGE_OVERVIEW.md:56` — a scenario is "the unit of work",
  reusable/diffable; `ScenarioError`'s contract of rejecting malformed input.
- **Code location:** `mirage/scenario.py` `load_scenario` validates *presence*
  and *type* of fields but never their *values*. `mirage/noise.py:35`
  `_time_steps` does `dt = 1.0 / hz`.
- **Observed:** `pose_hz: 0` → `ZeroDivisionError` traceback.
  `duration_s: -5` → **no error at all**: exits 0 having created a real,
  empty, already-ended `sim` run in Balise ("Run 5 complete: 0 pose records,
  0 imu records sent"). Garbage in the telemetry store is worse than a crash.
- **Severity:** Medium.
- **Proposed fix:** validate in `load_scenario` — `duration_s > 0`,
  `pose_hz > 0`, `imu_hz > 0`, noise stds `>= 0`, fault `t >= 0`, windowed
  fault `duration_s > 0` — all raising `ScenarioError`.

### Finding A3 — "sensor **noise** spikes" fault type does not exist

- **Promised by:** `MIRAGE_OVERVIEW.md:40` — "**Sensor noise/dropout spikes** —
  a burst of unusually **noisy** or missing samples mid-run"; repeated in the
  roadmap at `MIRAGE_OVERVIEW.md:124` ("noise/dropout spikes").
- **Code location:** `mirage/faults.py:6` — `DATA_FAULT_TYPES = {"sensor_dropout"}`.
  Only the *dropout* half exists (`apply_sensor_dropout`, which thins every
  other sample inside the window). There is no `noise_spike` fault type, and
  `FaultEvent.__post_init__` would reject one. Nothing anywhere multiplies or
  inflates the noise std for a window.
- **Severity:** Medium — one of the four named fault types is half-missing.
- **Proposed fix:** add a `noise_spike` data fault with a magnitude multiplier
  applied to the pose/IMU noise std inside its window, applied in
  `mirage/noise.py`'s sample generation, plus tests.

### Finding A4 — "late delivery" half of the out-of-order fault does not exist

- **Promised by:** `MIRAGE_OVERVIEW.md:39` — "Out-of-order / **late delivery** —
  batches arrive with `seq`/`t` out of chronological order **or delayed well
  past generation time**"; `MIRAGE_OVERVIEW.md:124` ("out-of-order/**delayed**
  delivery").
- **Code location:** `mirage/delivery.py` `plan_delivery` implements only the
  reordering half (an adjacent-pair swap of two `DeliveryAction`s).
  `DeliveryAction` has no delay field; `mirage/cli.py` `execute_scenario`'s send
  loop has no notion of holding a batch back. `FaultEvent.duration_s` is
  ignored entirely for `out_of_order`.
- **Severity:** Low–Medium. The delivery-order half is real and tested; the
  "delayed well past generation time" half is unimplemented, and it is the half
  that actually exercises a backend's late-arrival handling.
- **Proposed fix:** either implement a `late_delivery` fault (defer an affected
  batch until the end of its stream's send sequence, `duration_s` controlling
  how far) or amend `MIRAGE_OVERVIEW.md:39`/`:124` to promise only reordering.
  Implementing is preferable — deferring a batch to the end of the sequence is
  a few lines in `plan_delivery` and directly exercises Balise's idempotency
  ledger under out-of-band arrival.

### Finding A5 — `mirage run`'s summary omits two of the three things it promises

- **Promised by:** `MIRAGE_OVERVIEW.md:49` — "prints a summary (records sent
  per stream, **faults triggered**, any **unrecovered errors**)".
- **Code location:** `mirage/cli.py` `run()` prints only
  `"Run {id} complete: N pose records, M imu records sent."`.
  `execute_scenario` returns only `{run_id, poses_sent, imu_sent}` — it never
  counts fault activations, and an unrecovered error escapes as an exception
  rather than being summarised (see A1).
- **Severity:** Low.
- **Proposed fix:** have `execute_scenario` count triggered faults by type and
  return them; print them in `run()`'s summary line.

### Finding A6 — `config_json` records the scenario name but not its params

- **Promised by:** `MIRAGE_OVERVIEW.md:49` — "`config_json` capturing the
  scenario **name/params**".
- **Code location:** `mirage/cli.py` `execute_scenario` sends
  `config_json={"scenario": scenario.name}`. Verified live: every run row in
  Balise has `"config_json": {"scenario": "integration-network-drop"}` and
  nothing else. A stored sim run is therefore not reproducible from Balise
  alone — you cannot tell what trajectory, rates, noise, or faults produced it.
- **Severity:** Medium. This is the one thing that makes a sim run
  self-describing next to real hardware runs, and it is also load-bearing for
  the results API in R1.
- **Proposed fix:** serialise trajectory type + params, sensor rates, noise
  config, and the fault timeline into `config_json`.

### Finding A7 — Stack section names numpy; numpy is not used or depended on

- **Promised by:** `MIRAGE_OVERVIEW.md:96` — "**Trajectory math**: numpy".
- **Code location:** `pyproject.toml` dependencies are `typer`, `httpx`,
  `pyyaml`. `grep -rn numpy mirage/ tests/ pyproject.toml` → no matches; all
  trajectory math is stdlib `math`.
- **Severity:** Low (doc-only; stdlib `math` is the better call for closed-form
  scalar primitives, so the code is right and the doc is stale).
- **Proposed fix:** amend `MIRAGE_OVERVIEW.md:96` to say stdlib `math`.

### Audited and found clean (no finding)

- **README.md claims** — every one checked and true: the install/`mirage run`
  invocation, `mirage scenarios list`, `mirage scenarios show sharp-maneuver`,
  the three named library scenarios and their descriptions, "write your own
  scenario YAML and point `mirage run` at it directly", and both `pytest`
  invocations.
- **Trajectory primitives** — all four named primitives (`loop`,
  `straight_line`, `figure_eight`, `random_walk`) exist, are closed-form, and
  are unit-tested (`MIRAGE_OVERVIEW.md:120`).
- **Streams** — `poses`/`imu` only; no `frame_meta`/`ttc_estimates`/
  `fpga_metrics` fabricated anywhere, as `MIRAGE_OVERVIEW.md:82` requires.
- **No Balise coupling** — `IngestClient` imports no Balise code; base URL and
  API key are runtime config, never hardcoded.
- **`batch_id` stability on retry and duplicate resend** — the repo's single
  most important documented invariant, and it *is* tested
  (`test_send_batch_duplicate_resend_uses_unchanged_batch_id`,
  `test_send_batch_with_simulated_failure_retries_and_succeeds`) and now
  confirmed live against Balise's real ledger.
- **`network_drop`'s divergence from a literal connectivity cut** — real, but
  already explicitly documented in the Phase A plan's Global Constraints
  ("N independent single-retries, one per affected batch... worth knowing
  before assuming `network_drop` models a real network partition"). Disclosed,
  not a gap.
- **Scenario library** — the stretch goal's three scenarios exist, load, and
  are tested; `near-collision` was deliberately renamed `sharp-maneuver` with a
  documented rationale.
