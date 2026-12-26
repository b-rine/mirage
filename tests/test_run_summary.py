from unittest.mock import Mock

import httpx
from typer.testing import CliRunner

from mirage.batch import Batch
from mirage.cli import app, execute_scenario
from mirage.client import IngestClient
from mirage.delivery import triggered_faults
from mirage.faults import FaultEvent
from mirage.scenario import Scenario, SensorConfig, load_scenario
from mirage.trajectories import StraightLineTrajectory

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
    assert triggered_faults(faults, [batches], set()) == {"duplicate_batch": 1}


def test_single_sample_per_stream_does_not_trigger_dropout(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO + "  - {type: sensor_dropout, t: 1, duration_s: 0.01}\n")
    summary = execute_scenario(load_scenario(str(path)), _client())
    assert "sensor_dropout" not in summary["faults_triggered"]


def test_out_of_order_on_the_final_batch_does_not_count_as_triggered():
    batches = [_batch(0), _batch(1)]
    assert triggered_faults([FaultEvent(t=1.0, type="out_of_order")], [batches], set()) == {}
    assert triggered_faults([FaultEvent(t=0.0, type="out_of_order")], [batches], set()) == {
        "out_of_order": 1
    }


def test_out_of_order_needs_a_later_batch_in_the_same_stream():
    fault = FaultEvent(t=0.0, type="out_of_order")
    assert triggered_faults([fault], [[_batch(0)], [_batch(0)]], set()) == {}


def test_out_of_order_fault_skipped_by_an_adjacent_swap_does_not_count():
    batches = [_batch(i) for i in range(3)]
    faults = [FaultEvent(t=0.0, type="out_of_order"), FaultEvent(t=1.0, type="out_of_order")]
    assert triggered_faults(faults, [batches], set()) == {"out_of_order": 1}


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


def test_data_faults_count_actual_effects_once_across_streams(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO.split("faults:")[0] + """faults:
  - {type: sensor_dropout, t: 0, duration_s: 1}
  - {type: sensor_dropout, t: 0.1, duration_s: 0.5}
  - {type: sensor_dropout, t: 2, duration_s: 0.01}
  - {type: noise_spike, t: 0.03, duration_s: 0.01, magnitude: 1}
  - {type: noise_spike, t: 0, duration_s: 0.01, magnitude: 1}
  - {type: noise_spike, t: 0, duration_s: 0.01, magnitude: 1}
""")
    summary = execute_scenario(load_scenario(str(path)), _client())
    assert summary["faults_triggered"] == {"sensor_dropout": 1, "noise_spike": 2}


def _run_fault(duration, hz, fault):
    scenario = Scenario(
        "boundary", duration, StraightLineTrajectory(1), SensorConfig(hz, hz), [fault], seed=3
    )
    client = Mock(spec=IngestClient)
    summary = execute_scenario(scenario, client)
    return summary, client.send_batch.call_args_list


def test_fractional_rate_spike_includes_sample_at_start():
    summary, sends = _run_fault(4, 8.8, FaultEvent(3.75, "noise_spike", 0.01, magnitude=1))
    assert summary["faults_triggered"] == {"noise_spike": 1}
    pose, imu = [call.args[1].records[33] for call in sends]
    assert pose["t"] == imu["t"] == 3.75
    assert pose["y"] != 0 and imu["gy"] != 0


def test_dropout_excludes_sample_at_decimal_end():
    summary, _ = _run_fault(1, 10, FaultEvent(0.2, "sensor_dropout", 0.1))
    assert summary["poses_sent"] == summary["imu_sent"] == 11
    assert summary["faults_triggered"] == {}


def test_fractional_rate_duplicate_at_batch_end():
    summary, sends = _run_fault(91, 1.1, FaultEvent(90, "duplicate_batch"))
    assert summary["faults_triggered"] == {"duplicate_batch": 1}
    assert [call.args[1].t_max for call in sends].count(90) == 4


def test_network_drop_excludes_batch_starting_at_decimal_end():
    _, sends = _run_fault(1, 625, FaultEvent(0.01, "network_drop", 0.23))
    failures = [call.args[1].t_min for call in sends if call.kwargs["simulate_failure_once"]]
    assert failures == [0, 0.08, 0.16] * 2
