# mirage/client.py
from __future__ import annotations

import time
from typing import Literal

import httpx

from mirage.batch import Batch


class DeliveryError(Exception):
    pass


class IngestClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._http = http_client or httpx.Client()

    def _headers(self) -> dict:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def create_run(
        self,
        platform: str,
        source_type: Literal["real", "sim"],
        config_json: dict | None = None,
        git_commit: str | None = None,
    ) -> int:
        resp = self._http.post(
            f"{self.base_url}/runs",
            json={
                "platform": platform,
                "source_type": source_type,
                "config_json": config_json,
                "git_commit": git_commit,
            },
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.json()["id"]

    def end_run(self, run_id: int) -> None:
        resp = self._http.patch(
            f"{self.base_url}/runs/{run_id}",
            json={"mark_ended": True},
            headers=self._headers(),
        )
        resp.raise_for_status()

    def send_batch(
        self,
        run_id: int,
        batch: Batch,
        *,
        simulate_failure_once: bool = False,
        max_retries: int = 5,
        retry_backoff_s: float = 0.5,
    ) -> None:
        payload = {"batch_id": batch.batch_id, "records": batch.records}
        url = f"{self.base_url}/runs/{run_id}/{batch.stream}"
        failure_simulated = False
        attempt = 0
        while True:
            attempt += 1
            try:
                if simulate_failure_once and not failure_simulated:
                    failure_simulated = True
                    raise httpx.TransportError("simulated network drop")
                resp = self._http.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return
            except (httpx.TransportError, httpx.HTTPStatusError) as e:
                if attempt > max_retries:
                    raise DeliveryError(
                        f"Failed to deliver batch {batch.batch_id} for stream "
                        f"{batch.stream} after {max_retries} retries"
                    ) from e
                time.sleep(retry_backoff_s)
