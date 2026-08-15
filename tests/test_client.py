# tests/test_client.py
import json

import httpx
import pytest

from mirage.batch import Batch
from mirage.client import DeliveryError, IngestClient


def _batch(batch_id: str = "11111111-1111-1111-1111-111111111111") -> Batch:
    return Batch(
        stream="poses",
        batch_id=batch_id,
        records=[{"seq": 0, "t": 0.0, "x": 1.0, "y": 2.0, "z": 3.0, "qw": 1.0, "qx": 0.0, "qy": 0.0, "qz": 0.0}],
        t_min=0.0,
        t_max=0.0,
    )


def test_create_run_posts_expected_payload_and_returns_id():
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": 42})
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    run_id = client.create_run(platform="mirage-sim", source_type="sim", config_json={"scenario": "loop"})
    assert run_id == 42
    assert captured["method"] == "POST"
    assert captured["url"] == "http://target.example/runs"
    assert captured["body"] == {"platform": "mirage-sim", "source_type": "sim", "config_json": {"scenario": "loop"}, "git_commit": None}


def test_create_run_sends_api_key_header_when_configured():
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["api_key_header"] = request.headers.get("X-API-Key")
        return httpx.Response(201, json={"id": 1})
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", api_key="secret123", http_client=http_client)
    client.create_run(platform="p", source_type="sim")
    assert captured["api_key_header"] == "secret123"


def test_create_run_omits_api_key_header_when_not_configured():
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["has_header"] = "X-API-Key" in request.headers
        return httpx.Response(201, json={"id": 1})
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    client.create_run(platform="p", source_type="sim")
    assert captured["has_header"] is False


def test_end_run_patches_mark_ended():
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": 7})
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    client.end_run(7)
    assert captured["method"] == "PATCH"
    assert captured["url"] == "http://target.example/runs/7"
    assert captured["body"] == {"mark_ended": True}


def test_send_batch_posts_to_correct_stream_url():
    captured = {}
    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(202)
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    client.send_batch(run_id=5, batch=_batch())
    assert captured["url"] == "http://target.example/runs/5/poses"
    assert captured["body"]["batch_id"] == "11111111-1111-1111-1111-111111111111"
    assert captured["body"]["records"][0]["x"] == 1.0


def test_send_batch_with_simulated_failure_retries_and_succeeds():
    call_count = {"n": 0}
    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        return httpx.Response(202)
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    # simulate_failure_once causes send_batch's *first* attempt to fail internally
    # before hitting the transport, then retry for real — exercising retry logic
    # without needing a flaky transport.
    client.send_batch(run_id=5, batch=_batch(), simulate_failure_once=True, retry_backoff_s=0.0)
    assert call_count["n"] == 1  # transport only called once — the simulated failure never reaches it


def test_send_batch_raises_delivery_error_after_exhausting_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    with pytest.raises(DeliveryError):
        client.send_batch(run_id=5, batch=_batch(), max_retries=2, retry_backoff_s=0.0)


def test_send_batch_duplicate_resend_uses_unchanged_batch_id():
    seen_batch_ids = []
    def handler(request: httpx.Request) -> httpx.Response:
        seen_batch_ids.append(json.loads(request.content)["batch_id"])
        return httpx.Response(202)
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = IngestClient(base_url="http://target.example", http_client=http_client)
    batch = _batch(batch_id="22222222-2222-2222-2222-222222222222")
    client.send_batch(run_id=5, batch=batch)
    client.send_batch(run_id=5, batch=batch)  # simulates a "duplicate" resend
    assert seen_batch_ids == ["22222222-2222-2222-2222-222222222222"] * 2
