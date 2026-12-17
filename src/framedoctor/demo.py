"""Generate reproducible synthetic runs and separate evaluation labels."""

from pathlib import Path

import numpy as np

from framedoctor.ingest import (
    DataError,
    Frame,
    LogEvent,
    Manifest,
    Run,
    json_text,
    read_manifest,
    write_run,
)

WARMUP_MS = 800.0
MEASUREMENT_MS = 24_000.0
RUNS_PER_ARM = 12


def simulated_trace(
    rng: np.random.Generator, affected: bool
) -> tuple[tuple[Frame, ...], list[float]]:
    run_center = 8.0 + rng.normal(0.0, 0.045)
    starts = (
        set(145 + np.arange(15) * 188 + rng.integers(-22, 23, size=15))
        if affected
        else set()
    )
    spike_timestamps = []
    remaining = 0
    elapsed = 0.0
    measured_index = 0
    frames = []
    while elapsed < WARMUP_MS + MEASUREMENT_MS:
        if elapsed >= WARMUP_MS:
            if measured_index in starts:
                remaining = 4
                spike_timestamps.append(elapsed)
            measured_index += 1
        if remaining:
            duration = float(rng.normal(25.0, 0.65))
            remaining -= 1
        else:
            duration = float(rng.normal(run_center, 0.18))
        frames.append(Frame(len(frames), round(elapsed, 6), round(duration, 6)))
        elapsed += duration
    return tuple(frames), spike_timestamps


def simulated_logs(
    run_id: str, rng: np.random.Generator, spike_timestamps: list[float]
) -> tuple[LogEvent, ...]:
    noise = rng.uniform(WARMUP_MS, WARMUP_MS + MEASUREMENT_MS, size=24)
    rows = [
        (time, "assets", "WARN", "Texture streaming queue above target")
        for time in noise[::2]
    ] + [(time, "metrics", "INFO", "Telemetry sample recorded") for time in noise[1::2]]
    rows.append(
        (WARMUP_MS + 36.0, "shader", "INFO", "Background shader compilation completed")
    )
    rows.extend(
        (time - 1.0, "shader", "INFO", "Shader compilation started")
        for time in spike_timestamps
    )
    return tuple(
        LogEvent(
            event_id=f"event-{index:03d}",
            run_id=run_id,
            elapsed_ms=round(float(time), 6),
            service=service,
            level=level,
            message=message,
        )
        for index, (time, service, level, message) in enumerate(sorted(rows), start=1)
    )


def generate_demo(dataset: Path, seed: int) -> None:
    rngs = iter(np.random.SeedSequence(seed).spawn(4 * RUNS_PER_ARM))
    labels = []
    planned_runs = []
    profiles = [("x", "Simulated GPU X"), ("y", "Simulated GPU Y")]
    for profile, gpu in profiles:
        for build in ("A", "B"):
            for number in range(1, RUNS_PER_ARM + 1):
                run_id = f"synthetic-{profile}-{build}-{number:02d}"
                child = next(rngs)
                manifest = Manifest(
                    schema_version=1,
                    run_id=run_id,
                    build_id=build,
                    scene="Courtyard",
                    resolution="1920x1080",
                    settings_hash="demo-high-v1",
                    cpu="Simulated CPU",
                    gpu=gpu,
                    os="Simulated OS",
                    driver="sim-driver-1",
                    source_type="simulated_game",
                    measurement_protocol="fixed-courtyard-pass-v1",
                    warmup_ms=WARMUP_MS,
                    measurement_ms=MEASUREMENT_MS,
                    seed=int(child.generate_state(1, dtype=np.uint64)[0]),
                )
                path = dataset / "runs" / run_id
                if path.exists() or path.is_symlink():
                    existing = read_manifest(path / "manifest.json")
                    if path.is_symlink() or existing.model_dump(
                        exclude={"seed"}
                    ) != manifest.model_dump(exclude={"seed"}):
                        raise DataError(
                            f"{path}: existing run does not match the demo manifest"
                        )

                affected = profile == "x" and build == "B"
                label = "shader_compilation_bursts" if affected else None
                labels.append({"run_id": run_id, "injected_fault": label})
                planned_runs.append((path, manifest, affected))
    for path, manifest, affected in planned_runs:
        rng = np.random.default_rng(manifest.seed)
        frames, spike_timestamps = simulated_trace(rng, affected)
        logs = simulated_logs(manifest.run_id, rng, spike_timestamps)
        write_run(path, Run(manifest, frames, logs))

    (dataset / "evaluation.json").write_text(
        json_text(
            {"source_type": "simulated_game", "generator_seed": seed, "runs": labels}
        ),
        encoding="utf-8",
    )
