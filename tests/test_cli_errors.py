import httpx
import pytest
from typer.testing import CliRunner

from mirage.cli import app
from mirage.client import DeliveryError, IngestClient
from mirage.scenario import ScenarioError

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
    from mirage.scenario import load_scenario

    with pytest.raises(ScenarioError):
        load_scenario(str(tmp_path / "absent.yaml"))


def test_delivery_error_is_importable_for_cli_handling():
    assert issubclass(DeliveryError, Exception)
