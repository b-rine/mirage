# Mirage Gap Audit — 2026-08-22

Audit of the Mirage repo (24 commits, `main` @ `f01f6fc`) against its own
`MIRAGE_OVERVIEW.md`, its `README.md`, and the portfolio spec
`/home/brian/projects/autonomy-infra-projects.md` § 2.

---

## Part 1 — Reconciliation: two documents describe two different projects

### The disagreement

| | `MIRAGE_OVERVIEW.md` (repo spec) | `autonomy-infra-projects.md` § 2 (portfolio spec) |
|---|---|---|
| Title | "Mirage — **Synthetic Sensor-Stream Generator**" | "Mirage — **Simulation Orchestration Service**" |
| Unit of work | one `mirage run scenario.yaml` CLI invocation | a `job` row submitted to a service |
| Persistence | none (stateless CLI) | Postgres: `scenarios(...)`, `jobs(id, scenario_id, overrides_json, status, balise_run_id, timeout_s, started_at, finished_at)` |
| Execution | in-process, synchronous | Postgres-backed queue + a worker that pulls queued jobs |
| Timeouts | none | worker wall-clock watchdog (`jobs.timeout_s`), separate from the scenario's `max_duration_s` |
| API | none | `POST /scenarios`, `POST /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/results`, `GET /jobs?scenario_id=&guidance_mode=` |
| Volume | "loop the CLI for volume" | Milestone 3: batch sweeps across N seeds/noise configs |

### Verdict: **deliberately re-scoped away. Do not build it.**

The service layer is genuinely absent — no `jobs` table, no `balise_run_id`, no
queue, no worker, no API, and no FastAPI/SQLAlchemy/Alembic dependency
anywhere (`pyproject.toml` deps are exactly `typer`, `httpx`, `pyyaml`). But
its absence is a decision, not an oversight. `MIRAGE_OVERVIEW.md` is the
repo's own design document, and it re-scopes the project four separate ways:

1. **It renames the project.** `MIRAGE_OVERVIEW.md:1` is "Mirage — Synthetic
   Sensor-Stream Generator", against the portfolio spec's "Mirage — Simulation
   Orchestration Service". The opening sentence redefines it to match:
   "Mirage generates synthetic pose/IMU data from config-driven scenarios and
   streams it into any backend...", where the portfolio spec's opener is
   "Turns ad hoc Isaac Sim / PX4 SITL scripts into a submittable, queryable
   service." Different thing, stated in the first line.

2. **It rules out the infrastructure the service requires.**
   `MIRAGE_OVERVIEW.md:99` — "No GPU, **no new infrastructure** — Phase A is a
   pip-installable CLI tool." A Mirage-owned Postgres database, migrations, an
   API server, and a long-running worker daemon are new infrastructure. (This
   line is scoped to Phase A, so on its own it defers rather than cancels — but
   it does not stand on its own.)

3. **It answers the volume question that Milestone 3 exists to answer.**
   `MIRAGE_OVERVIEW.md:106` — "one run per CLI invocation; **loop the CLI for
   volume**". Batch sweeps across N seeds/noise configs is exactly "volume",
   and the overview names an alternative mechanism for it. Reading line 106 as
   *only* a ban on simultaneity misses that its second clause is an affirmative
   execution model, not a caveat. Line 115 repeats it: "Mirage stays
   single-run-per-invocation **by design**."

4. **It takes an explicit anti-platform stance.**
   `MIRAGE_OVERVIEW.md:147`, in Prior Art — `evo` is cited as "a narrow,
   composable Python tool that does one job... and **a model for keeping Mirage
   itself narrowly scoped rather than becoming a platform**." A scenario
   registry + job queue + worker + results API is the platform shape being
   rejected here by name.

Structurally, the overview is also exhaustive rather than partial: "Core
Components" enumerates exactly six (scenario config, trajectory generator,
noise model, fault injector, generic ingest client, CLI) and terminates at a
CLI; the Phase A roadmap enumerates exactly seven steps and contains no
service step; the Phase A/B split is engine-vs-Isaac-Sim, with no phase into
which a service would ever fall. And the repo followed it: all 24 commits and
both plan docs implement that scope, and `f01f6fc` declares "Phase A is done"
with only two open items (live tests, GPU-blocked Phase B).

What Phase A built maps cleanly onto the portfolio spec's **Milestone 1**
("Manual scenario runner (script, not service)"). Milestones 2–4 were not
skipped by accident; the project was redefined so that they are not its
milestones.

**Correction of an earlier draft of this audit.** The first version of this
document concluded the opposite — that the service was "never built and never
deliberately re-scoped away", and should therefore be built. That conclusion
rested on the absence of a sentence explicitly cancelling the service, and on
reading `MIRAGE_OVERVIEW.md:106`/`:115` as narrowly about concurrency. An
independent Codex review challenged both, and it was right: an implicit
re-scope enacted through a rename, an infrastructure exclusion, a stated
alternative volume mechanism, an anti-platform design stance, and an
exhaustive component list is a deliberate re-scope. Demanding a literal
cancellation sentence sets a standard no re-scope would ever meet. The
portfolio spec's Timeline Load Check ("drop Mirage's milestone 3... rather than
cutting the service outright") shows only that the portfolio author considered
the service load-bearing *when that document was written*; it does not give the
older document precedence over the project's own later one.

### Finding R1 — the two specs are irreconcilable and nothing in the repo says so

- **Promised by:** nothing — that is the finding. The portfolio spec still
  describes Mirage as an orchestration service; `MIRAGE_OVERVIEW.md` describes
  a generator and CLI; neither document acknowledges the other, so a reader
  arriving at either one cannot tell which is current.
- **Code location:** N/A — documentation only.
- **Severity:** Medium (as a documentation gap). **Not** an implementation gap.
- **Proposed fix:** record the re-scope in `MIRAGE_OVERVIEW.md` — state that
  the portfolio spec's orchestration-service design is superseded, and why.
  **Do not build the service as a "gap fix."** If a submittable/queryable
  Mirage is still wanted, it is a new product decision needing its own
  approval and its own phase, not something smuggled in under an audit.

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
- **Proposed fix:** validate in `load_scenario` — non-empty `name`,
  `duration_s > 0`, `pose_hz > 0`, `imu_hz > 0`, noise stds `>= 0`, fault
  `t >= 0`, windowed fault `duration_s > 0`, positive `random_walk` bounds, and
  a finite check on every numeric field — all raising `ScenarioError`. The
  finite check is not theoretical: Balise types record `t` as
  `Annotated[float, Field(allow_inf_nan=False)]`, so a NaN reaching the wire is
  a 422 from the server rather than a clean local error.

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
- **Proposed fix:** add a `noise_spike` data fault carrying an explicit
  `magnitude` (extra standard deviation, **added** to the scenario's base
  noise for the duration of the window). A *multiplier* would be the obvious
  design and is wrong: every shipped scenario and every test fixture is free to
  set `pose_std_m: 0.0`, and any multiple of zero is zero, so a multiplicative
  spike would silently do nothing. Requires a new `magnitude` field on
  `FaultEvent` and threading the fault list into `mirage/noise.py`'s sample
  generation.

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
- **Proposed fix:** implement a `late_delivery` fault *and* correct the doc.
  The engine is not real-time — it sends as fast as the network allows — so
  "delayed well past generation time" cannot mean wall-clock delay without
  inventing a clock. The honest semantic is ordinal: an affected batch is
  deferred to the **end of its stream's send sequence**, so it arrives after
  every batch generated later than it. That is genuinely out-of-band arrival
  and exercises the same backend behaviour, and `MIRAGE_OVERVIEW.md:39` should
  say so rather than implying wall-clock lateness.

### Finding A5 — `mirage run`'s summary omits two of the three things it promises

- **Promised by:** `MIRAGE_OVERVIEW.md:49` — "prints a summary (records sent
  per stream, **faults triggered**, any **unrecovered errors**)".
- **Code location:** `mirage/cli.py` `run()` prints only
  `"Run {id} complete: N pose records, M imu records sent."`.
  `execute_scenario` returns only `{run_id, poses_sent, imu_sent}` — it never
  counts fault activations, and an unrecovered error escapes as an exception
  rather than being summarised (see A1).
- **Severity:** Low.
- **Proposed fix:** have `execute_scenario` count faults *actually triggered*
  by type — not the count configured in the YAML, which is what
  `mirage scenarios list` already shows and is a different number (a fault
  scheduled past `duration_s` is configured but never triggers) — and return
  them for `run()` to print. The "unrecovered errors" half is A1's job.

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

### Finding A8 — runs are not reproducible: the noise RNG is never seeded

- **Promised by:** `MIRAGE_OVERVIEW.md:26` — "Scenarios are **reusable,
  diffable**... the way a regression-test suite would"; `MIRAGE_OVERVIEW.md:60`
  lists `seed` among the parameters a primitive takes; the whole premise of a
  "known-tricky case" library is that a case reproduces.
- **Code location:** `mirage/cli.py` `execute_scenario(scenario, client,
  rng=None)` does `rng = rng or random.Random()` — a fresh, unseeded RNG per
  invocation. There is no top-level `seed` in the scenario schema
  (`mirage/scenario.py` `Scenario`) and no `--seed` flag on `mirage run`. Only
  `RandomWalkTrajectory` takes a seed, and that seeds waypoint layout, not the
  sensor noise added on top of it.
- **Observed:** running the identical scenario object twice through
  `execute_scenario` produced first-record `x` values of `0.0513…` and
  `-0.1311…`. The same YAML produces different data every time.
- **Severity:** Medium. It is the difference between a regression suite and a
  random data generator, and it is a prerequisite for A6 being useful (there is
  no point recording params in `config_json` if the params do not determine the
  output).
- **Proposed fix:** optional top-level `seed:` in the scenario schema, threaded
  into `execute_scenario`'s RNG, plus a `--seed` CLI flag that overrides it;
  record the effective seed in `config_json` (A6). Absent seed keeps today's
  nondeterministic behaviour.

### Finding A9 — the overview's network-drop description is false, and the correction lives only in a plan doc

- **Promised by:** `MIRAGE_OVERVIEW.md:37` — "**Network drops** — the client
  loses connectivity for a window, then must recover and **deliver the
  backlog**."
- **Code location:** `mirage/delivery.py` `FaultSchedule.network_drop_active`
  + `mirage/client.py` `send_batch(simulate_failure_once=True)`. The real
  behaviour is N *independent* single-attempt failures — one per batch
  overlapping the window — each immediately retried after a 0.5 s backoff.
  There is no connectivity window, no buffer, and no backlog flush.
- **Note:** this divergence *is* accurately documented — in
  `docs/superpowers/plans/2026-08-13-mirage-phase-a-core-engine.md`'s Global
  Constraints, which spells it out precisely. But a reader of the public
  overview is told something untrue, and plan docs are not where an operator
  looks.
- **Severity:** Low (doc-only; the behaviour is a reasonable model and is
  disclosed somewhere).
- **Proposed fix:** move the plan doc's honest description into
  `MIRAGE_OVERVIEW.md:37`.

### Finding A10 — a permanently failed delivery leaves an un-ended run in Balise with no operator signal

- **Promised by:** `MIRAGE_OVERVIEW.md:49` — the CLI "marks `ended_at`... and
  prints a summary (... any unrecovered errors)".
- **Code location:** `mirage/cli.py` `execute_scenario` calls
  `client.create_run(...)` before delivery and `client.end_run(run_id)` only
  after every batch succeeds. A `DeliveryError` in between propagates, so the
  run row exists in Balise, is partially populated, and has `ended_at IS NULL`
  forever — and the CLI's output does not name it.
- **Note:** the Phase A plan's fifth review pass discovered this empirically
  and reasoned it is not worth "fixing" by marking a partial run as cleanly
  ended (which would misrepresent it) or by adding a failure status (which
  would extend Balise's contract). That reasoning is sound. What is missing is
  the operator signal.
- **Severity:** Low.
- **Proposed fix:** fold into A1 — the error message the CLI prints on
  `DeliveryError` should name the `run_id` left un-ended, so the orphan is
  findable. No contract change needed.

### Finding A11 — client retry applies only to batch sends, not run lifecycle calls (disclosed, not a defect)

- `MIRAGE_OVERVIEW.md:42` describes the client as "implementing retry-on-failure
  buffering"; `mirage/client.py` retries only `send_batch`, while `create_run`
  and `end_run` call `raise_for_status()` once. The Phase A plan reviewed this
  and accepted it deliberately ("the overview scopes fault injection to batch
  delivery specifically, not run-lifecycle calls").
- **Severity:** Informational. Listed so it is not re-discovered as a bug. The
  practical consequence — a raw `httpx.ConnectError` traceback when the target
  is down — is A1's problem, not a retry-policy problem.

### Finding A12 — `scenarios/` is not packaged, against the "pip-installable CLI tool" framing (disclosed, not a defect)

- `MIRAGE_OVERVIEW.md:99` calls Phase A "a pip-installable CLI tool", but
  `pyproject.toml`'s `[tool.setuptools.packages.find]` includes only `mirage*`,
  so `mirage scenarios list` — which defaults to a `scenarios/` directory
  relative to the working directory — only works from a repo checkout. The
  scenario-library plan considered packaging the YAML and rejected it with a
  written rationale (Mirage is not published to PyPI; every documented example
  already assumes a checkout).
- **Severity:** Informational. Consistent with `README.md`, which documents the
  checkout workflow. No change proposed.

### Observation (no finding) — Mirage knows exact ground truth and never declares it

Balise's `runs` table has a `ground_truth_end_pose_json` column, settable via
`PATCH /runs/{id}`, and its `GET /runs/{id}/summary` computes a `drift_meters`
from it. Verified live: a Mirage run reports `"drift_meters": null,
"drift_note": "not computed (no ground truth declared)"`. Mirage's trajectories
are closed-form, so it knows the exact end pose for free. This is *not* filed
as a finding: `MIRAGE_OVERVIEW.md:110` scopes VIO accuracy scoring to Phase B,
and the overview's ingest contract lists only `{platform, source_type,
config_json, git_commit}`. Recorded as an opportunity for whoever scopes
Phase B, not as an unmet promise.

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

---

## Part 4 — Resolution

| Finding | Outcome | Commit |
|---|---|---|
| R1 orchestration service | **Not built** — re-scope recorded in `MIRAGE_OVERVIEW.md` ("Relationship to the portfolio spec") and `README.md` | `bd4eb67` |
| A1 tracebacks on bad input | Fixed — clean one-line errors, exit 1; delivery failure names the un-ended run (closes A10) | `eaf97c3` |
| A2 no value validation | Fixed — `load_scenario` rejects non-positive/non-finite/empty values | `daf95da` |
| A3 no `noise_spike` fault | Fixed — additive-magnitude data fault | `74360e9` |
| A4 no late delivery | Fixed — `late_delivery` defers a batch to the end of its stream; doc corrected to the ordinal semantics | `736820e`, `bd4eb67` |
| A5 incomplete summary | Fixed — triggered (not configured) fault counts, plus an explicit no-unrecovered-errors line | `aa789bd` |
| A6 thin `config_json` | Fixed — full trajectory/sensor/noise/fault/seed record | `7967041` |
| A7 stale numpy claim | Fixed — doc now says stdlib `math` | `bd4eb67` |
| A8 unseeded runs | Fixed — `seed:` in the scenario, `--seed` on the CLI, recorded in `config_json` | `572913e` |
| A9 false network-drop description | Fixed — overview now describes the real per-batch retry behaviour | `bd4eb67` |
| A10 orphaned un-ended runs | Fixed as part of A1 | `eaf97c3` |
| A11 lifecycle calls don't retry | No change — deliberate, documented; its user-visible symptom was A1's | — |
| A12 `scenarios/` not packaged | No change — deliberate, documented | — |

Live integration tests run against a real Balise instance throughout: 129
passed with `MIRAGE_TEST_BALISE_URL` set, 126 passed / 3 skipped without it.

### Not verified

- Behaviour against any target other than Balise. The client is contract-only
  by construction, but no second implementation of the contract exists to
  prove it.
- `long-duration-stress` end-to-end against live Balise (10 minutes of
  simulated time at 200 Hz IMU); the shorter scenarios and the full unit suite
  were run live instead.
- Phase B / Isaac Sim — untouched, GPU-blocked, out of scope.
