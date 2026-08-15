# mirage/cli.py
from __future__ import annotations

import random

import typer

from mirage.batch import build_imu_batches, build_pose_batches
from mirage.client import IngestClient
from mirage.delivery import FaultSchedule, plan_delivery
from mirage.faults import apply_sensor_dropout
from mirage.noise import generate_imu_samples, generate_pose_samples
from mirage.scenario import Scenario, load_scenario

app = typer.Typer()


# Typer collapses a single-command app into "no subcommand name needed" mode
# (so `mirage scenario.yaml --target ...` would work but `mirage run
# scenario.yaml --target ...` would not — "run" gets swallowed as the
# scenario_path argument instead of being recognized as a subcommand).
# Registering any callback forces Typer to keep `run` as a real subcommand,
# matching the documented CLI contract (`mirage run scenario.yaml --target
# <url>`, MIRAGE_OVERVIEW.md).
@app.callback()
def callback() -> None:
    """Mirage: synthetic sensor-stream generator."""


def _build_client(base_url: str, api_key: str | None) -> IngestClient:
    return IngestClient(base_url=base_url, api_key=api_key)


def execute_scenario(
    scenario: Scenario,
    client: IngestClient,
    rng: random.Random | None = None,
    platform: str = "mirage-sim",
) -> dict:
    rng = rng or random.Random()
    noise = scenario.sensors.noise

    pose_samples = generate_pose_samples(
        scenario.trajectory, scenario.duration_s, scenario.sensors.pose_hz, noise.pose_std_m, rng
    )
    imu_samples = generate_imu_samples(
        scenario.trajectory,
        scenario.duration_s,
        scenario.sensors.imu_hz,
        noise.imu_accel_std,
        noise.imu_gyro_std,
        rng,
    )

    pose_samples = apply_sensor_dropout(pose_samples, scenario.faults)
    imu_samples = apply_sensor_dropout(imu_samples, scenario.faults)

    pose_batches = build_pose_batches(pose_samples)
    imu_batches = build_imu_batches(imu_samples)

    schedule = FaultSchedule(scenario.faults)
    pose_actions = plan_delivery(pose_batches, schedule)
    imu_actions = plan_delivery(imu_batches, schedule)

    run_id = client.create_run(
        platform=platform, source_type="sim", config_json={"scenario": scenario.name}
    )

    sent = {"poses": 0, "imu": 0}
    for stream_name, actions in (("poses", pose_actions), ("imu", imu_actions)):
        for action in actions:
            client.send_batch(
                run_id, action.batch, simulate_failure_once=action.simulate_failure_once
            )
            sent[stream_name] += len(action.batch.records)
            if action.duplicate:
                client.send_batch(run_id, action.batch)

    client.end_run(run_id)

    return {"run_id": run_id, "poses_sent": sent["poses"], "imu_sent": sent["imu"]}


@app.command()
def run(
    scenario_path: str = typer.Argument(..., help="Path to a scenario YAML file"),
    target: str = typer.Option(..., "--target", help="Base URL of the ingest backend"),
    api_key: str | None = typer.Option(None, "--api-key", help="Optional API key for the target"),
) -> None:
    scenario = load_scenario(scenario_path)
    client = _build_client(target, api_key)
    summary = execute_scenario(scenario, client)
    typer.echo(
        f"Run {summary['run_id']} complete: "
        f"{summary['poses_sent']} pose records, {summary['imu_sent']} imu records sent."
    )


if __name__ == "__main__":
    app()
