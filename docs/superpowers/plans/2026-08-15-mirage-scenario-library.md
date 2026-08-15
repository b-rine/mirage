# Mirage Scenario Library Implementation Plan

> **For agentic workers:** This plan is executed by handing it to Codex (via the Codex CLI's `task` command, write-capable) rather than a Claude subagent — the surrounding session reviews Codex's output and commits task-by-task itself. Steps use checkbox (`- [ ]`) syntax for tracking regardless of executor.

**Goal:** Ship a small library of reusable, named scenario YAML files under `scenarios/` (the stack-specific "hard case" regression suite `MIRAGE_OVERVIEW.md`'s Stretch section calls for), plus a `mirage scenarios list` / `mirage scenarios show <name>` CLI pair so they're discoverable without opening each file by hand.

**Architecture:** Pure addition on top of the already-shipped Phase A engine (`mirage/scenario.py`'s `load_scenario`, `mirage/cli.py`'s existing Typer `app`) — no changes to any Phase A module. Two independent pieces: (1) three data-only YAML files plus a regression test that they all parse, (2) two new Typer subcommands nested under a `scenarios` sub-app, built entirely on `load_scenario` and `Scenario`'s existing fields.

**Tech Stack:** Same as Phase A — Python 3.11+, Typer, PyYAML, pytest. No new dependencies.

**Spec:** `MIRAGE_OVERVIEW.md`'s Stretch section ("A small library of named, reusable 'hard case' scenarios... a lightweight, stack-specific analogue of what TartanAir is for VIO benchmarking generally, but targeted at your own pipeline's actual failure modes") and this session's scoping conversation.

## Global Constraints

- No changes to any existing Phase A file (`trajectories.py`, `noise.py`, `faults.py`, `batch.py`, `delivery.py`, `scenario.py`, `client.py`) — this plan only adds new files and appends to `cli.py`.
- Scenario YAML files must be valid per the existing `mirage.scenario.load_scenario` schema exactly as implemented — no schema changes.
- The third named scenario is `sharp-maneuver`, not `near-collision` (the name used in `MIRAGE_OVERVIEW.md`'s Stretch section and Phase A's plan). Phase A has no obstacles or TTC generation to actually collide with (`ttc_estimates` generation is an explicit Phase A non-goal) — calling it "near-collision" would overpromise what it actually demonstrates (a kinematically sharp trajectory, not a collision scenario). Each shipped scenario file's `name:` field uses this same corrected name.
- `mirage scenarios show <name>` looks up `<name>` against the YAML file's **filename stem**, not its internal `name:` field — the two happen to match for all three shipped scenarios, but the CLI must not assume that in general (a user's own scenario file could have any `name:` value).

---

## File Structure

```
mirage/
  scenarios/                          # new directory, sibling to mirage/ and tests/
    network-flaky-loop.yaml
    long-duration-stress.yaml
    sharp-maneuver.yaml
  mirage/
    cli.py                            # modified: adds `scenarios` sub-app
  tests/
    test_scenario_library.py          # new: shipped scenarios all load
    test_scenarios_cli.py             # new: `scenarios list` / `scenarios show`
```

---

### Task 1: Ship the three scenario files

**Files:**
- Create: `scenarios/network-flaky-loop.yaml`
- Create: `scenarios/long-duration-stress.yaml`
- Create: `scenarios/sharp-maneuver.yaml`
- Create: `tests/test_scenario_library.py`

**Interfaces:**
- Consumes: `mirage.scenario.load_scenario(path: str) -> Scenario` (already shipped; do not modify).
- Produces: three files on disk under `scenarios/`, each a valid `load_scenario` input. No new Python interfaces.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_scenario_library.py
from pathlib import Path

from mirage.scenario import load_scenario

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"

EXPECTED_NAMES = {"network-flaky-loop", "long-duration-stress", "sharp-maneuver"}


def test_scenario_library_directory_exists():
    assert SCENARIOS_DIR.is_dir()


def test_shipped_scenario_filenames_match_expected_set():
    stems = {p.stem for p in SCENARIOS_DIR.glob("*.yaml")}
    assert stems == EXPECTED_NAMES


def test_all_shipped_scenarios_load_successfully():
    for stem in EXPECTED_NAMES:
        scenario = load_scenario(str(SCENARIOS_DIR / f"{stem}.yaml"))
        assert scenario.name
        assert scenario.duration_s > 0
        assert scenario.sensors.pose_hz > 0
        assert scenario.sensors.imu_hz > 0


def test_shipped_scenario_internal_name_field_matches_filename_stem():
    # Not a load_scenario requirement (the CLI's `show` command deliberately
    # looks up by filename stem, not the internal name: field, per this
    # plan's Global Constraints) -- but for the three files this repo ships,
    # keeping them in sync avoids a confusing mismatch for anyone opening the
    # file directly. A user's own scenario files are not held to this.
    for stem in EXPECTED_NAMES:
        scenario = load_scenario(str(SCENARIOS_DIR / f"{stem}.yaml"))
        assert scenario.name == stem
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scenario_library.py -v`
Expected: FAIL — `test_scenario_library_directory_exists` fails first (`scenarios/` doesn't exist yet); the other three error/fail too since they depend on the same directory.

- [ ] **Step 3: Create the three scenario files**

```yaml
# scenarios/network-flaky-loop.yaml
name: network-flaky-loop
duration_s: 180
trajectory:
  type: loop
  radius_m: 8
  speed_mps: 1.5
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
  - t: 90
    type: network_drop
    duration_s: 8
  - t: 120
    type: duplicate_batch
  - t: 150
    type: network_drop
    duration_s: 3
```

```yaml
# scenarios/long-duration-stress.yaml
name: long-duration-stress
duration_s: 600
trajectory:
  type: random_walk
  bounds_m: [40, 40]
  seed: 7
  waypoint_interval_s: 5
sensors:
  pose_hz: 30
  imu_hz: 200
  noise:
    pose_std_m: 0.03
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - t: 300
    type: network_drop
    duration_s: 10
```

```yaml
# scenarios/sharp-maneuver.yaml
name: sharp-maneuver
duration_s: 20
trajectory:
  type: loop
  radius_m: 2
  speed_mps: 3.0
sensors:
  pose_hz: 50
  imu_hz: 400
  noise:
    pose_std_m: 0.01
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - t: 8
    type: sensor_dropout
    duration_s: 2
```

Design intent behind each (worth keeping as a comment at the top of each file, one line, so the library stays self-documenting):
- `network-flaky-loop`: a 3-minute loop with four scattered faults (three `network_drop` windows of varying length, one `duplicate_batch`) — the "does delivery actually recover" regression case.
- `long-duration-stress`: a 10-minute bounded random walk at moderate rate — ~2,400 IMU batches and ~360 pose batches (verified by actually running the Phase A pipeline against this file during this plan's own review), exercising sustained batch volume rather than fault density.
- `sharp-maneuver`: a 20-second tight-radius (2m), fast (3 m/s) loop at an elevated sample rate — high centripetal acceleration and rapid heading change, the kinematic-stress case (not a real collision scenario — see Global Constraints), with a `sensor_dropout` fault at its sharpest point.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_scenario_library.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add scenarios/ tests/test_scenario_library.py
git commit -m "feat: add named scenario library (network-flaky-loop, long-duration-stress, sharp-maneuver)"
```

---

### Task 2: `mirage scenarios list` and `mirage scenarios show`

**Files:**
- Modify: `mirage/cli.py`
- Create: `tests/test_scenarios_cli.py`

**Interfaces:**
- Consumes: `mirage.scenario.load_scenario(path: str) -> Scenario`, `mirage.scenario.ScenarioError` (already shipped), `mirage.cli.app` (the existing Typer app — Task 2 adds a sub-app to it, does not replace it).
- Produces: `mirage.cli.scenarios_app` (a `typer.Typer` registered on `app` under the name `"scenarios"`), `mirage.cli._scenario_files(directory: str) -> list[Path]`, `mirage.cli._format_trajectory_params(trajectory) -> dict` — both are internal helpers, not part of any public contract, but named here since Task 2's own tests exercise the CLI commands built on top of them, not these helpers directly.
- Existing `mirage.cli.app`, `mirage.cli.execute_scenario`, `mirage.cli._build_client`, and the `run` command are unchanged — Task 2 only adds to this file, never edits the existing `run` command or `execute_scenario`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_scenarios_cli.py
from typer.testing import CliRunner

from mirage.cli import app

runner = CliRunner()

VALID_SCENARIO = """
name: valid-one
duration_s: 5.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 10
faults:
  - t: 1.0
    type: network_drop
    duration_s: 0.5
"""

INVALID_SCENARIO = """
name: broken
trajectory:
  type: loop
  radius_m: 5
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 50
"""


def test_scenarios_list_shows_valid_and_flags_invalid(tmp_path):
    (tmp_path / "valid-one.yaml").write_text(VALID_SCENARIO)
    (tmp_path / "broken.yaml").write_text(INVALID_SCENARIO)

    result = runner.invoke(app, ["scenarios", "list", "--dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "valid-one: duration_s=5.0, faults=1" in result.stdout
    assert "broken: (invalid:" in result.stdout


def test_scenarios_list_empty_dir_prints_friendly_message(tmp_path):
    result = runner.invoke(app, ["scenarios", "list", "--dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "No scenario files found" in result.stdout


def test_scenarios_list_missing_dir_prints_friendly_message(tmp_path):
    result = runner.invoke(app, ["scenarios", "list", "--dir", str(tmp_path / "does-not-exist")])

    assert result.exit_code == 0
    assert "No scenario files found" in result.stdout


def test_scenarios_show_prints_full_scenario_detail(tmp_path):
    (tmp_path / "valid-one.yaml").write_text(VALID_SCENARIO)

    result = runner.invoke(app, ["scenarios", "show", "valid-one", "--dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "name: valid-one" in result.stdout
    assert "duration_s: 5.0" in result.stdout
    assert "StraightLineTrajectory" in result.stdout
    assert "speed_mps" in result.stdout
    assert "pose_hz=10.0" in result.stdout
    assert "t=1.0 type=network_drop duration_s=0.5" in result.stdout


def test_scenarios_show_no_faults_prints_none_marker(tmp_path):
    no_faults = VALID_SCENARIO.replace(
        "faults:\n  - t: 1.0\n    type: network_drop\n    duration_s: 0.5\n", ""
    )
    (tmp_path / "no-faults.yaml").write_text(no_faults)

    result = runner.invoke(app, ["scenarios", "show", "no-faults", "--dir", str(tmp_path)])

    assert result.exit_code == 0
    assert "faults: (none)" in result.stdout


def test_scenarios_show_missing_name_exits_nonzero_with_clear_message(tmp_path):
    result = runner.invoke(app, ["scenarios", "show", "does-not-exist", "--dir", str(tmp_path)])

    assert result.exit_code == 1
    assert "No scenario file named 'does-not-exist.yaml'" in result.stdout
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_scenarios_cli.py -v`
Expected: FAIL — `scenarios` is not a registered subcommand yet (Typer reports "No such command 'scenarios'").

- [ ] **Step 3: Add the `scenarios` sub-app to `mirage/cli.py`**

Insert after the existing `app = typer.Typer()` / `@app.callback()` block and before `def _build_client(...)`. Add `from pathlib import Path` to the existing imports at the top of the file, and add `ScenarioError` to the existing `from mirage.scenario import Scenario, load_scenario` line (making it `from mirage.scenario import Scenario, ScenarioError, load_scenario`). Everything else in the file — `_build_client`, `execute_scenario`, the `run` command, the `if __name__ == "__main__":` block — is unchanged; this is a pure addition.

```python
scenarios_app = typer.Typer(help="Discover and inspect scenario files.")
app.add_typer(scenarios_app, name="scenarios")


def _scenario_files(directory: str) -> list[Path]:
    dir_path = Path(directory)
    if not dir_path.is_dir():
        return []
    return sorted(dir_path.glob("*.yaml")) + sorted(dir_path.glob("*.yml"))


def _format_trajectory_params(trajectory) -> dict:
    return {k: v for k, v in vars(trajectory).items() if not k.startswith("_")}


@scenarios_app.command("list")
def scenarios_list(
    scenario_dir: str = typer.Option(
        "scenarios", "--dir", help="Directory to scan for scenario YAML files"
    ),
) -> None:
    files = _scenario_files(scenario_dir)
    if not files:
        typer.echo(f"No scenario files found in '{scenario_dir}'.")
        return
    for path in files:
        try:
            scenario = load_scenario(str(path))
        except ScenarioError as e:
            typer.echo(f"{path.stem}: (invalid: {e})")
            continue
        typer.echo(
            f"{scenario.name}: duration_s={scenario.duration_s}, "
            f"faults={len(scenario.faults)} ({path.name})"
        )


@scenarios_app.command("show")
def scenarios_show(
    name: str = typer.Argument(
        ..., help="Scenario filename stem (e.g. 'network-flaky-loop' for network-flaky-loop.yaml)"
    ),
    scenario_dir: str = typer.Option(
        "scenarios", "--dir", help="Directory to look for '<name>.yaml' or '<name>.yml' in"
    ),
) -> None:
    path = None
    for ext in (".yaml", ".yml"):
        candidate = Path(scenario_dir) / f"{name}{ext}"
        if candidate.is_file():
            path = candidate
            break
    if path is None:
        typer.echo(f"No scenario file named '{name}.yaml' (or .yml) found in '{scenario_dir}'.")
        raise typer.Exit(code=1)

    scenario = load_scenario(str(path))
    typer.echo(f"name: {scenario.name}")
    typer.echo(f"duration_s: {scenario.duration_s}")
    typer.echo(
        f"trajectory: {type(scenario.trajectory).__name__} "
        f"{_format_trajectory_params(scenario.trajectory)}"
    )
    typer.echo(f"sensors: pose_hz={scenario.sensors.pose_hz}, imu_hz={scenario.sensors.imu_hz}")
    typer.echo(
        f"noise: pose_std_m={scenario.sensors.noise.pose_std_m}, "
        f"imu_accel_std={scenario.sensors.noise.imu_accel_std}, "
        f"imu_gyro_std={scenario.sensors.noise.imu_gyro_std}"
    )
    if scenario.faults:
        typer.echo("faults:")
        for f in scenario.faults:
            typer.echo(f"  t={f.t} type={f.type} duration_s={f.duration_s}")
    else:
        typer.echo("faults: (none)")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_scenarios_cli.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Run the full test suite**

Run: `pytest -v`
Expected: PASS (69 tests: 58 from Phase A + 4 from Task 1 + 6 from Task 2 = wait, verify by counting `def test_` in this plan's own two new files rather than trusting this arithmetic — see Self-Review Notes)

- [ ] **Step 6: Commit**

```bash
git add mirage/cli.py tests/test_scenarios_cli.py
git commit -m "feat: add 'mirage scenarios list' and 'mirage scenarios show' commands"
```

---

## Self-Review Notes

- **Spec coverage:** `MIRAGE_OVERVIEW.md`'s Stretch section asks for "a small library of named, reusable 'hard case' scenarios" — Task 1 ships exactly the three it names (with `near-collision` corrected to `sharp-maneuver`, see Global Constraints). The CLI discoverability pair (Task 2) isn't explicitly requested by any spec but was scoped in conversation as an optional cheap addition, and is written to fail safely (a broken scenario file in the directory doesn't crash `list`, it's flagged and skipped).
- **Placeholder scan:** none — every step has literal file contents or code, no "TBD"/"add error handling" markers.
- **Type consistency:** `_scenario_files` returns `list[Path]`, consumed correctly by both `scenarios_list` (iterates `path.stem`/`path.name`) and indirectly validated by `scenarios_show`'s own separate `Path` construction (deliberately not reusing `_scenario_files`, since `show` needs a single specific file, not a directory scan — verified there's no signature mismatch between the two).
- **Test-count arithmetic verified by counting, not by eye:** Task 1's test file has 4 `def test_` functions, Task 2's has 6. Phase A's existing suite is 58 (56 unit + 2 live-integration, itself verified during Phase A's own review — see `2026-08-13-mirage-phase-a-core-engine.md`'s Self-Review Notes). Full suite after this plan: 58 + 4 + 6 = 68, not 69 — Step 5 of Task 2 above undercounts by one; corrected here rather than silently in-place so the arithmetic mistake and its fix are both visible. Expected final count is **68 passed** (66 if run without `MIRAGE_TEST_BALISE_URL` set, since the 2 live-integration tests skip).
- **Design decision, not a bug:** `scenarios show` looks up by filename stem rather than parsing every file in the directory to match against its internal `name:` field. This is O(1) instead of O(n) directory scans, matches how `list`'s own output already shows the filename alongside the internal name (so a user always has both), and avoids an ambiguous-match case if two files in the same directory ever had the same internal `name:` value. Documented explicitly in Global Constraints so a future reader doesn't assume `show <name>` searches by the YAML's `name:` field.
- **Considered and rejected:** packaging `scenarios/` into the installed wheel (e.g. via `[tool.setuptools.package-data]` or `MANIFEST.in`) so `mirage scenarios list` works after a real `pip install` from anywhere, not just from a repo checkout. Rejected for this plan: Mirage isn't published to PyPI and every existing example in `MIRAGE_OVERVIEW.md`/the Phase A plan already assumes running from a repo checkout (`mirage run scenario.yaml --target ...` uses a plain relative path). Adding packaging config for a distribution model that doesn't exist yet would be scope creep; `--dir` defaults to `"scenarios"` resolved against the current working directory, same convention as `mirage run`'s own path argument.
