# tests/test_cli.py
import json
import random

import httpx
import pytest
from typer.testing import CliRunner

from mirage.cli import app, execute_scenario
from mirage.client import IngestClient
from mirage.scenario import load_scenario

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


def _make_client_against_fake_backend():
    requests = []
    next_run_id = {"value": 100}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, str(request.url), request.content))
        if request.method == "POST" and str(request.url).endswith("/runs"):
            return httpx.Response(201, json={"id": next_run_id["value"]})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": next_run_id["value"]})
        return httpx.Response(202)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    return client, requests


def test_execute_scenario_creates_run_sends_batches_and_ends_run(tmp_path):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)
    scenario = load_scenario(str(path))
    client, requests = _make_client_against_fake_backend()

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    assert summary["run_id"] == 100
    assert summary["poses_sent"] == 11  # 1.0s @ 10hz inclusive of t=0 and t=1.0
    assert summary["imu_sent"] == 11

    methods = [m for m, _, _ in requests]
    assert methods[0] == "POST"  # create run
    assert methods[-1] == "PATCH"  # end run
    pose_posts = [u for m, u, _ in requests if m == "POST" and u.endswith("/poses")]
    imu_posts = [u for m, u, _ in requests if m == "POST" and u.endswith("/imu")]
    assert len(pose_posts) == 1  # 11 records fit in one default-size batch
    assert len(imu_posts) == 1


def test_cli_run_command_invokes_pipeline(tmp_path, monkeypatch):
    path = tmp_path / "scenario.yaml"
    path.write_text(SIMPLE_SCENARIO)

    created = {}

    def fake_client_factory(base_url, api_key):
        client, requests = _make_client_against_fake_backend()
        created["requests"] = requests
        return client

    monkeypatch.setattr("mirage.cli._build_client", fake_client_factory)

    runner = CliRunner()
    result = runner.invoke(app, ["run", str(path), "--target", "http://target.example"])

    assert result.exit_code == 0
    assert "Run 100 complete" in result.stdout
    assert len(created["requests"]) > 0
