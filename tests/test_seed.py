import json

import httpx
import pytest
from typer.testing import CliRunner

from mirage.cli import app, execute_scenario
from mirage.client import IngestClient
from mirage.scenario import ScenarioError, load_scenario

runner = CliRunner()

SEEDED = """
name: seeded
seed: 1234
duration_s: 0.5
trajectory:
  type: straight_line
  speed_mps: 1.0
sensors:
  pose_hz: 4
  imu_hz: 4
  noise:
    pose_std_m: 0.1
"""


def _capture_client():
    posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and str(request.url).endswith("/runs"):
            return httpx.Response(201, json={"id": 1})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": 1})
        # batch_id is deliberately not seeded — the seed fixes the sample
        # data, not batch identity
        posts.append(json.loads(request.content)["records"])
        return httpx.Response(202)

    client = IngestClient(
        base_url="http://target.example",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    return client, posts


def _write(tmp_path, text):
    path = tmp_path / "s.yaml"
    path.write_text(text)
    return str(path)


def test_scenario_seed_is_parsed(tmp_path):
    assert load_scenario(_write(tmp_path, SEEDED)).seed == 1234


def test_scenario_without_seed_has_none(tmp_path):
    assert load_scenario(_write(tmp_path, SEEDED.replace("seed: 1234\n", ""))).seed is None


def test_non_integer_seed_rejected(tmp_path):
    with pytest.raises(ScenarioError, match="seed"):
        load_scenario(_write(tmp_path, SEEDED.replace("seed: 1234", "seed: not-a-number")))


def test_same_seed_produces_identical_samples(tmp_path):
    scenario = load_scenario(_write(tmp_path, SEEDED))
    runs = []
    for _ in range(2):
        client, posts = _capture_client()
        execute_scenario(scenario, client)
        runs.append(posts)
    assert runs[0] == runs[1]


def test_different_seed_produces_different_samples(tmp_path):
    a = load_scenario(_write(tmp_path, SEEDED))
    b = load_scenario(_write(tmp_path, SEEDED.replace("seed: 1234", "seed: 9999")))
    out = []
    for scenario in (a, b):
        client, posts = _capture_client()
        execute_scenario(scenario, client)
        out.append(posts)
    assert out[0] != out[1]


def test_explicit_seed_argument_overrides_scenario_seed(tmp_path):
    scenario = load_scenario(_write(tmp_path, SEEDED))
    client, posts_default = _capture_client()
    summary_default = execute_scenario(scenario, client)
    client, posts_override = _capture_client()
    summary_override = execute_scenario(scenario, client, seed=9999)

    assert summary_default["seed"] == 1234
    assert summary_override["seed"] == 9999
    assert posts_default != posts_override


def test_cli_seed_flag_overrides_scenario_seed(tmp_path, monkeypatch):
    path = _write(tmp_path, SEEDED)
    captured = {}

    def factory(base_url, api_key):
        client, posts = _capture_client()
        captured.setdefault("runs", []).append(posts)
        return client

    monkeypatch.setattr("mirage.cli._build_client", factory)

    first = runner.invoke(app, ["run", path, "--target", "http://t.example"])
    second = runner.invoke(app, ["run", path, "--target", "http://t.example", "--seed", "9999"])

    assert first.exit_code == 0 and second.exit_code == 0
    assert captured["runs"][0] != captured["runs"][1]
