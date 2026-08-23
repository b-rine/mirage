import json

import httpx

from mirage.cli import execute_scenario
from mirage.client import IngestClient
from mirage.scenario import load_scenario

SCENARIO = """
name: cfg
seed: 42
duration_s: 2.0
trajectory:
  type: loop
  radius_m: 3.0
  speed_mps: 1.5
sensors:
  pose_hz: 10
  imu_hz: 20
  noise:
    pose_std_m: 0.02
    imu_accel_std: 0.05
    imu_gyro_std: 0.01
faults:
  - t: 1.0
    type: noise_spike
    duration_s: 0.5
    magnitude: 2.0
  - t: 1.5
    type: duplicate_batch
"""


def _run(tmp_path, **kwargs):
    path = tmp_path / "s.yaml"
    path.write_text(SCENARIO)
    scenario = load_scenario(str(path))
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and str(request.url).endswith("/runs"):
            captured["body"] = json.loads(request.content)
            return httpx.Response(201, json={"id": 7})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": 7})
        return httpx.Response(202)

    client = IngestClient(
        base_url="http://t.example",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    execute_scenario(scenario, client, **kwargs)
    return captured["body"]["config_json"]


def test_config_json_records_scenario_name(tmp_path):
    assert _run(tmp_path)["scenario"] == "cfg"


def test_config_json_records_trajectory_type_and_params(tmp_path):
    traj = _run(tmp_path)["trajectory"]
    assert traj["type"] == "loop"
    assert traj["radius_m"] == 3.0
    assert traj["speed_mps"] == 1.5


def test_config_json_records_sensor_rates_and_noise(tmp_path):
    sensors = _run(tmp_path)["sensors"]
    assert sensors["pose_hz"] == 10.0
    assert sensors["imu_hz"] == 20.0
    assert sensors["noise"] == {
        "pose_std_m": 0.02,
        "imu_accel_std": 0.05,
        "imu_gyro_std": 0.01,
    }


def test_config_json_records_duration_and_fault_timeline(tmp_path):
    cfg = _run(tmp_path)
    assert cfg["duration_s"] == 2.0
    assert cfg["faults"] == [
        {"t": 1.0, "type": "noise_spike", "duration_s": 0.5, "magnitude": 2.0},
        {"t": 1.5, "type": "duplicate_batch", "duration_s": 0.0, "magnitude": 0.0},
    ]


def test_config_json_records_the_effective_seed(tmp_path):
    assert _run(tmp_path)["seed"] == 42
    assert _run(tmp_path, seed=99)["seed"] == 99


def test_config_json_is_json_serialisable(tmp_path):
    json.dumps(_run(tmp_path))
