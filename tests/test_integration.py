# tests/test_integration.py
import os
import random

import httpx
import pytest

from mirage.cli import execute_scenario
from mirage.client import IngestClient
from mirage.scenario import load_scenario

BALISE_URL = os.environ.get("MIRAGE_TEST_BALISE_URL")
BALISE_API_KEY = os.environ.get("MIRAGE_TEST_BALISE_API_KEY", "balise-dev-key")

pytestmark = pytest.mark.skipif(
    not BALISE_URL, reason="set MIRAGE_TEST_BALISE_URL to a running Balise instance to run these"
)


def _fixture_path(name: str) -> str:
    return os.path.join(os.path.dirname(__file__), "fixtures", name)


def test_network_drop_scenario_delivers_complete_data():
    scenario = load_scenario(_fixture_path("network_drop_scenario.yaml"))
    client = IngestClient(base_url=BALISE_URL, api_key=BALISE_API_KEY)

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    expected_count = int(scenario.duration_s * scenario.sensors.pose_hz) + 1
    assert summary["poses_sent"] == expected_count

    resp = httpx.get(
        f"{BALISE_URL}/runs/{summary['run_id']}/poses", headers={"X-API-Key": BALISE_API_KEY}
    )
    resp.raise_for_status()
    rows = resp.json()
    assert len(rows) == expected_count
    ts = sorted(r["t"] for r in rows)
    assert ts == sorted(set(ts))  # no duplicate t values landed


def test_duplicate_batch_scenario_produces_no_extra_rows():
    scenario = load_scenario(_fixture_path("duplicate_batch_scenario.yaml"))
    client = IngestClient(base_url=BALISE_URL, api_key=BALISE_API_KEY)

    summary = execute_scenario(scenario, client, rng=random.Random(1))

    expected_count = int(scenario.duration_s * scenario.sensors.pose_hz) + 1

    resp = httpx.get(
        f"{BALISE_URL}/runs/{summary['run_id']}/poses", headers={"X-API-Key": BALISE_API_KEY}
    )
    resp.raise_for_status()
    rows = resp.json()
    # The duplicate resend must be a no-op: row count matches the unique
    # record count, not double.
    assert len(rows) == expected_count


def test_late_delivery_scenario_delivers_complete_data():
    scenario = load_scenario(_fixture_path("late_delivery_scenario.yaml"))
    client = IngestClient(base_url=BALISE_URL, api_key=BALISE_API_KEY)

    summary = execute_scenario(scenario, client)

    expected_count = int(scenario.duration_s * scenario.sensors.pose_hz) + 1
    assert summary["faults_triggered"] == {"late_delivery": 1, "noise_spike": 1}

    resp = httpx.get(
        f"{BALISE_URL}/runs/{summary['run_id']}/poses", headers={"X-API-Key": BALISE_API_KEY}
    )
    resp.raise_for_status()
    rows = resp.json()
    # a batch arriving after every later batch must still land exactly once
    assert len(rows) == expected_count
    ts = sorted(r["t"] for r in rows)
    assert ts == sorted(set(ts))
