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
    # The CLI looks up scenarios by filename stem. Matching names make the
    # bundled files easier to identify. The loader accepts other names too.
    for stem in EXPECTED_NAMES:
        scenario = load_scenario(str(SCENARIOS_DIR / f"{stem}.yaml"))
        assert scenario.name == stem
