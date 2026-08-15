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
