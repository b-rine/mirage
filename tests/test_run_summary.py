import httpx
from typer.testing import CliRunner

from mirage.batch import Batch
from mirage.cli import app, execute_scenario
from mirage.client import IngestClient
from mirage.delivery import triggered_faults
from mirage.faults import FaultEvent
from mirage.scenario import load_scenario

runner = CliRunner()

SCENARIO = """
name: summary
seed: 3
duration_s: 4.0
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 30
  imu_hz: 30
faults:
  - t: 1.0
    type: network_drop
    duration_s: 0.5
  - t: 2.0
    type: duplicate_batch
  - t: 99.0
    type: duplicate_batch
"""


def _batch(i):
    return Batch(stream="poses", batch_id=f"b{i}", records=[], t_min=float(i), t_max=float(i) + 0.9)


def test_triggered_faults_counts_only_faults_that_intersect_real_data():
    batches = [_batch(i) for i in range(3)]
    faults = [
        FaultEvent(t=1.0, type="duplicate_batch"),
        FaultEvent(t=99.0, type="duplicate_batch"),
    ]
    assert triggered_faults(faults, [batches], []) == {"duplicate_batch": 1}


def test_triggered_faults_counts_data_faults_against_sample_times():
    faults = [FaultEvent(t=1.0, type="sensor_dropout", duration_s=1.0)]
    assert triggered_faults(faults, [], [0.0, 1.5, 3.0]) == {"sensor_dropout": 1}
    assert triggered_faults(faults, [], [0.0, 3.0]) == {}


def test_out_of_order_on_the_final_batch_does_not_count_as_triggered():
    batches = [_batch(0), _batch(1)]
    assert triggered_faults([FaultEvent(t=1.0, type="out_of_order")], [batches], []) == {}
    assert triggered_faults([FaultEvent(t=0.0, type="out_of_order")], [batches], []) == {
        "out_of_order": 1
    }


def test_out_of_order_needs_a_later_batch_in_the_same_stream():
    fault = FaultEvent(t=0.0, type="out_of_order")
    assert triggered_faults([fault], [[_batch(0)], [_batch(0)]], []) == {}


def test_out_of_order_fault_skipped_by_an_adjacent_swap_does_not_count():
    batches = [_batch(i) for i in range(3)]
    faults = [FaultEvent(t=0.0, type="out_of_order"), FaultEvent(t=1.0, type="out_of_order")]
    assert triggered_faults(faults, [batches], []) == {"out_of_order": 1}


def _client():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and str(request.url).endswith("/runs"):
            return httpx.Response(201, json={"id": 7})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": 7})
        return httpx.Response(202)

    return IngestClient(
        base_url="http://t.example",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_execute_scenario_returns_triggered_fault_counts(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO)
    summary = execute_scenario(load_scenario(str(path)), _client())
    # the scenario configures three faults; the one at t=99 is past duration_s
    assert summary["faults_triggered"] == {"network_drop": 1, "duplicate_batch": 1}


def test_cli_prints_triggered_faults(tmp_path, monkeypatch):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO)
    monkeypatch.setattr("mirage.cli._build_client", lambda base_url, api_key: _client())
    result = runner.invoke(app, ["run", str(path), "--target", "http://t.example"])
    assert result.exit_code == 0
    assert "network_drop" in result.stdout
    assert "duplicate_batch" in result.stdout


def test_cli_prints_no_faults_marker_when_none_trigger(tmp_path, monkeypatch):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO.split("faults:")[0])
    monkeypatch.setattr("mirage.cli._build_client", lambda base_url, api_key: _client())
    result = runner.invoke(app, ["run", str(path), "--target", "http://t.example"])
    assert result.exit_code == 0
    assert "faults triggered: none" in result.stdout
