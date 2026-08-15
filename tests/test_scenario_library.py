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
