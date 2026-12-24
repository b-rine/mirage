# mirage/cli.py
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import NoReturn

import httpx
import typer

from mirage.batch import build_imu_batches, build_pose_batches
from mirage.client import DeliveryError, IngestClient
from mirage.delivery import FaultSchedule, plan_delivery, triggered_faults
from mirage.faults import apply_sensor_dropout
from mirage.noise import ImuSample, PoseSample, generate_imu_samples, generate_pose_samples
from mirage.scenario import Scenario, ScenarioError, load_scenario, scenario_config_json

app = typer.Typer()


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {message}")
    raise typer.Exit(code=1)


# forces Typer to keep "run" as a real subcommand (it collapses to
# single-command mode with only one @app.command() otherwise)
@app.callback()
def callback() -> None:
    """Mirage: synthetic sensor-stream generator."""


scenarios_app = typer.Typer(help="Discover and inspect scenario files.")
app.add_typer(scenarios_app, name="scenarios")


def _scenario_files(directory: str) -> list[Path]:
    dir_path = Path(directory)
    if not dir_path.is_dir():
        return []
    return sorted(dir_path.glob("*.yaml")) + sorted(dir_path.glob("*.yml"))


def _format_trajectory_params(trajectory) -> dict:
    return {k: v for k, v in vars(trajectory).items() if not k.startswith("_")}


@scenarios_app.command("list")
def scenarios_list(
    scenario_dir: str = typer.Option(
        "scenarios", "--dir", help="Directory to scan for scenario YAML files"
    ),
) -> None:
    files = _scenario_files(scenario_dir)
    if not files:
        typer.echo(f"No scenario files found in '{scenario_dir}'.")
        return
    for path in files:
        try:
            scenario = load_scenario(str(path))
        except ScenarioError as e:
            typer.echo(f"{path.stem}: (invalid: {e})")
            continue
        typer.echo(
            f"{scenario.name}: duration_s={scenario.duration_s}, "
            f"faults={len(scenario.faults)} ({path.name})"
        )


@scenarios_app.command("show")
def scenarios_show(
    name: str = typer.Argument(
        ..., help="Scenario filename stem (e.g. 'network-flaky-loop' for network-flaky-loop.yaml)"
    ),
    scenario_dir: str = typer.Option(
        "scenarios", "--dir", help="Directory to look for '<name>.yaml' or '<name>.yml' in"
    ),
) -> None:
    path = None
    for ext in (".yaml", ".yml"):
        candidate = Path(scenario_dir) / f"{name}{ext}"
        if candidate.is_file():
            path = candidate
            break
    if path is None:
        typer.echo(f"No scenario file named '{name}.yaml' (or .yml) found in '{scenario_dir}'.")
        raise typer.Exit(code=1)

    try:
        scenario = load_scenario(str(path))
    except ScenarioError as e:
        _fail(str(e))
    typer.echo(f"name: {scenario.name}")
    typer.echo(f"duration_s: {scenario.duration_s}")
    typer.echo(f"seed: {scenario.seed if scenario.seed is not None else '(unseeded)'}")
    typer.echo(
        f"trajectory: {type(scenario.trajectory).__name__} "
        f"{_format_trajectory_params(scenario.trajectory)}"
    )
    typer.echo(f"sensors: pose_hz={scenario.sensors.pose_hz}, imu_hz={scenario.sensors.imu_hz}")
    typer.echo(
        f"noise: pose_std_m={scenario.sensors.noise.pose_std_m}, "
        f"imu_accel_std={scenario.sensors.noise.imu_accel_std}, "
        f"imu_gyro_std={scenario.sensors.noise.imu_gyro_std}"
    )
    if scenario.faults:
        typer.echo("faults:")
        for f in scenario.faults:
            typer.echo(f"  t={f.t} type={f.type} duration_s={f.duration_s}")
    else:
        typer.echo("faults: (none)")


def _build_client(base_url: str, api_key: str | None) -> IngestClient:
    return IngestClient(base_url=base_url, api_key=api_key)


def _generate_samples(
    scenario: Scenario, rng: random.Random
) -> tuple[list[PoseSample], list[ImuSample]]:
    noise = scenario.sensors.noise
    try:
        pose_samples = generate_pose_samples(
            scenario.trajectory,
            scenario.duration_s,
            scenario.sensors.pose_hz,
            noise.pose_std_m,
            rng,
            scenario.faults,
        )
        imu_samples = generate_imu_samples(
            scenario.trajectory,
            scenario.duration_s,
            scenario.sensors.imu_hz,
            noise.imu_accel_std,
            noise.imu_gyro_std,
            rng,
            scenario.faults,
        )
        finite = all(
            math.isfinite(v)
            for samples in (pose_samples, imu_samples)
            for s in samples
            for v in vars(s).values()
        )
    except (ValueError, OverflowError):
        finite = False
    if not finite:
        raise ScenarioError("scenario values are too extreme: generated samples are not finite")
    return pose_samples, imu_samples


def execute_scenario(
    scenario: Scenario,
    client: IngestClient,
    rng: random.Random | None = None,
    platform: str = "mirage-sim",
    seed: int | None = None,
) -> dict:
    effective_seed = seed if seed is not None else scenario.seed
    rng = rng or random.Random(effective_seed)
    pose_samples, imu_samples = _generate_samples(scenario, rng)

    # captured before dropout thins them, so a dropout window still counts as
    # triggered even if it removed every sample in range
    generated_times = [s.t for s in pose_samples] + [s.t for s in imu_samples]

    pose_samples = apply_sensor_dropout(pose_samples, scenario.faults)
    imu_samples = apply_sensor_dropout(imu_samples, scenario.faults)

    pose_batches = build_pose_batches(pose_samples)
    imu_batches = build_imu_batches(imu_samples)

    schedule = FaultSchedule(scenario.faults)
    pose_actions = plan_delivery(pose_batches, schedule)
    imu_actions = plan_delivery(imu_batches, schedule)

    fired = triggered_faults(scenario.faults, [pose_batches, imu_batches], generated_times)

    run_id = client.create_run(
        platform=platform,
        source_type="sim",
        config_json=scenario_config_json(scenario, effective_seed),
    )

    sent = {"poses": 0, "imu": 0}
    try:
        for stream_name, actions in (("poses", pose_actions), ("imu", imu_actions)):
            for action in actions:
                client.send_batch(
                    run_id, action.batch, simulate_failure_once=action.simulate_failure_once
                )
                sent[stream_name] += len(action.batch.records)
                if action.duplicate:
                    client.send_batch(run_id, action.batch)
    except DeliveryError as e:
        raise DeliveryError(f"{e}. Run {run_id} was left un-ended on the target.") from e

    client.end_run(run_id)

    return {
        "run_id": run_id,
        "poses_sent": sent["poses"],
        "imu_sent": sent["imu"],
        "seed": effective_seed,
        "faults_triggered": fired,
    }


@app.command()
def run(
    scenario_path: str = typer.Argument(..., help="Path to a scenario YAML file"),
    target: str = typer.Option(..., "--target", help="Base URL of the ingest backend"),
    api_key: str | None = typer.Option(None, "--api-key", help="Optional API key for the target"),
    seed: int | None = typer.Option(
        None, "--seed", help="Override the scenario's own seed for reproducible noise"
    ),
) -> None:
    try:
        scenario = load_scenario(scenario_path)
    except ScenarioError as e:
        _fail(str(e))

    client = _build_client(target, api_key)
    try:
        summary = execute_scenario(scenario, client, seed=seed)
    except (ScenarioError, DeliveryError) as e:
        _fail(str(e))
    except httpx.HTTPError as e:
        _fail(f"could not reach target '{target}': {e}")
    fired = summary["faults_triggered"]
    fired_text = (
        ", ".join(f"{name} x{count}" for name, count in sorted(fired.items())) if fired else "none"
    )
    typer.echo(
        f"Run {summary['run_id']} complete: "
        f"{summary['poses_sent']} pose records, {summary['imu_sent']} imu records sent; "
        f"faults triggered: {fired_text}; no unrecovered errors."
    )


if __name__ == "__main__":
    app()
