import httpx
import pytest
from typer.testing import CliRunner

from mirage.cli import app
from mirage.client import DeliveryError, IngestClient
from mirage.scenario import ScenarioError, load_scenario

runner = CliRunner()

SIMPLE_SCENARIO = """
name: smoke-test
duration_s: 1.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 10
  imu_hz: 10
"""


def _assert_clean_failure(result):
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), (
        f"expected a clean exit, got {result.exception!r}"
    )
    assert "Error:" in result.stdout


def test_run_missing_scenario_file_reports_cleanly(tmp_path):
    result = runner.invoke(
        app, ["run", str(tmp_path / "nope.yaml"), "--target", "http://target.example"]
    )
    _assert_clean_failure(result)
    assert "nope.yaml" in result.stdout


def test_run_malformed_yaml_reports_cleanly(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("name: bad\n  duration_s: [\n")
    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])
    _assert_clean_failure(result)


def test_run_missing_required_field_reports_cleanly(tmp_path):
    path = tmp_path / "miss.yaml"
    path.write_text("name: nofields\nduration_s: 1\n")
    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])
    _assert_clean_failure(result)


def test_scenarios_show_invalid_file_reports_cleanly(tmp_path):
    (tmp_path / "broken.yaml").write_text("name: bad\n  duration_s: [\n")
    result = runner.invoke(app, ["scenarios", "show", "broken", "--dir", str(tmp_path)])
    _assert_clean_failure(result)


def test_run_unreachable_target_reports_cleanly(tmp_path, monkeypatch):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(
        "mirage.cli._build_client",
        lambda base_url, api_key: IngestClient(
            base_url=base_url, http_client=httpx.Client(transport=httpx.MockTransport(refuse))
        ),
    )
    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])
    _assert_clean_failure(result)


def test_run_permanent_delivery_failure_names_the_unended_run(tmp_path, monkeypatch):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and str(request.url).endswith("/runs"):
            return httpx.Response(201, json={"id": 4242})
        return httpx.Response(500)

    monkeypatch.setattr(
        "mirage.cli._build_client",
        lambda base_url, api_key: IngestClient(
            base_url=base_url,
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )
    monkeypatch.setattr("mirage.client.time.sleep", lambda _: None)

    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])
    _assert_clean_failure(result)
    assert "4242" in result.stdout, "the orphaned run id must be reported so it can be found"


def test_load_scenario_missing_file_raises_scenario_error(tmp_path):
    with pytest.raises(ScenarioError):
        load_scenario(str(tmp_path / "absent.yaml"))


def test_delivery_error_is_importable_for_cli_handling():
    assert issubclass(DeliveryError, Exception)


@pytest.mark.parametrize("value", [".inf", ".nan"])
@pytest.mark.parametrize(
    "field, trajectory",
    [
        ("radius_m", "type: loop, radius_m: {}, speed_mps: 1"),
        ("speed_mps", "type: loop, radius_m: 2, speed_mps: {}"),
        ("speed_mps", "type: straight_line, speed_mps: {}"),
        ("heading_rad", "type: straight_line, speed_mps: 1, heading_rad: {}"),
        ("scale_m", "type: figure_eight, scale_m: {}, speed_mps: 1"),
        ("speed_mps", "type: figure_eight, scale_m: 2, speed_mps: {}"),
        ("bounds_m[0]", "type: random_walk, bounds_m: [{}, 2], seed: 1"),
        ("bounds_m[1]", "type: random_walk, bounds_m: [2, {}], seed: 1"),
        ("trajectory.seed", "type: random_walk, bounds_m: [2, 2], seed: {}"),
        (
            "waypoint_interval_s",
            "type: random_walk, bounds_m: [2, 2], seed: 1, waypoint_interval_s: {}",
        ),
    ],
)
def test_run_rejects_non_finite_trajectory_before_sending(
    tmp_path, monkeypatch, field, trajectory, value
):
    path = tmp_path / "scenario.yaml"
    path.write_text(
        "name: invalid\nduration_s: 1\n"
        f"trajectory: {{{trajectory.format(value)}}}\n"
        "sensors: {pose_hz: 10, imu_hz: 10}\n"
    )

    def unexpected_request(request):
        pytest.fail(f"Unexpected request to {request.url}")

    with httpx.Client(transport=httpx.MockTransport(unexpected_request)) as http_client:
        monkeypatch.setattr(
            "mirage.cli._build_client",
            lambda base_url, api_key: IngestClient(base_url=base_url, http_client=http_client),
        )
        result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])

    _assert_clean_failure(result)
    assert field in result.stdout
    assert "Traceback" not in result.output


@pytest.mark.parametrize(
    "field, duration, trajectory, seed",
    [
        ("duration_s", "true", "{type: straight_line, speed_mps: 1}", "1"),
        ("speed_mps", "1", "{type: straight_line, speed_mps: true}", "1"),
        ("speed_mps", "1", "{type: straight_line, speed_mps: 1" + "0" * 400 + "}", "1"),
        ("trajectory.seed", "1", "{type: random_walk, bounds_m: [2, 2], seed: true}", "1"),
        ("seed", "1", "{type: straight_line, speed_mps: 1}", "true"),
    ],
)
def test_load_scenario_rejects_booleans_and_overflowing_numbers(
    tmp_path, field, duration, trajectory, seed
):
    path = tmp_path / "scenario.yaml"
    path.write_text(
        f"name: invalid\nduration_s: {duration}\nseed: {seed}\ntrajectory: {trajectory}\n"
        "sensors: {pose_hz: 10, imu_hz: 10}\n"
    )
    with pytest.raises(ScenarioError, match=f"'{field}'"):
        load_scenario(str(path))


@pytest.mark.parametrize(
    "scenario",
    [
        "trajectory: {type: straight_line, speed_mps: 1.0e+308}",
        "trajectory: {type: loop, radius_m: 1.0e-300, speed_mps: 1.0e+308}",
        "trajectory: {type: random_walk, bounds_m: [1.0e+308, 2], seed: 1, waypoint_interval_s: 0.1}",
        "trajectory: {type: random_walk, bounds_m: [2, 2], seed: 1, waypoint_interval_s: 1.0e-300}",
        "duration_s: 1.0e+300",
        "sensors: {pose_hz: 1.0e+300, imu_hz: 10}",
        "sensors: {pose_hz: 10, imu_hz: 1.0e+308}",
        "sensors: {pose_hz: 10, imu_hz: 10, noise: {pose_std_m: 1.7e+308}}",
        "sensors: {pose_hz: 10, imu_hz: 10, noise: {imu_accel_std: 1.7e+308}}",
        "faults: [{t: 0, type: noise_spike, duration_s: 1, magnitude: 1.7e+308}]",
    ],
)
def test_run_rejects_extreme_values_before_sending(tmp_path, monkeypatch, scenario):
    fields = {
        "name": "extreme",
        "seed": "1",
        "duration_s": "3",
        "trajectory": "{type: straight_line, speed_mps: 1}",
        "sensors": "{pose_hz: 10, imu_hz: 10}",
    }
    key, value = scenario.split(": ", 1)
    path = tmp_path / "scenario.yaml"
    path.write_text("".join(f"{k}: {v}\n" for k, v in {**fields, key: value}.items()))

    def unexpected_request(request):
        pytest.fail(f"Unexpected request to {request.url}")

    with httpx.Client(transport=httpx.MockTransport(unexpected_request)) as http_client:
        monkeypatch.setattr(
            "mirage.cli._build_client",
            lambda base_url, api_key: IngestClient(base_url=base_url, http_client=http_client),
        )
        result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])

    _assert_clean_failure(result)


def test_sample_limit_counts_the_sample_at_time_zero(tmp_path):
    path = tmp_path / "scenario.yaml"
    template = (
        "name: long\nduration_s: {}\ntrajectory: {{type: straight_line, speed_mps: 1}}\n"
        "sensors: {{pose_hz: 1, imu_hz: {}}}\n"
    )
    # The decimal product falls just below the limit but rounds up as a float.
    path.write_text(template.format(3, 3333333.333333333))
    load_scenario(str(path))
    path.write_text(template.format(10000, 999.9999))
    load_scenario(str(path))
    path.write_text(template.format(10000, 1000))
    with pytest.raises(ScenarioError, match="'imu_hz' gives more than 10000000 samples"):
        load_scenario(str(path))
