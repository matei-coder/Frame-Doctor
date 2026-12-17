"""Match runs and estimate regression uncertainty using independent runs."""

import math
from collections import defaultdict
from dataclasses import asdict, dataclass, fields
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike

from framedoctor.evidence import build_log_evidence, evidence_id
from framedoctor.ingest import Frame, Run

Axis = Literal["build_id", "driver"]
BOOTSTRAP_RESAMPLES = 5_000
PERCENT_DECIMALS = 12
MATCH_FIELDS = (
    "build_id",
    "scene",
    "resolution",
    "settings_hash",
    "cpu",
    "gpu",
    "os",
    "driver",
    "source_type",
    "measurement_protocol",
    "warmup_ms",
    "measurement_ms",
)


@dataclass(frozen=True)
class DecisionSettings:
    min_runs: int = 10
    min_frames: int = 2_000
    threshold_pct: float = 10.0
    bootstrap_seed: int = 17

    def __post_init__(self):
        if self.min_runs < 1 or self.min_frames < 1 or self.bootstrap_seed < 0:
            raise ValueError(
                "minimum counts must be positive and the bootstrap seed nonnegative"
            )
        if not math.isfinite(self.threshold_pct) or self.threshold_pct < 0:
            raise ValueError("threshold must be finite and nonnegative")


@dataclass(frozen=True)
class Metrics:
    fps: float
    median_ms: float
    p95_ms: float
    p99_ms: float
    one_percent_low_fps: float


METRIC_UNITS = {
    "fps": "FPS",
    "median_ms": "ms",
    "p95_ms": "ms",
    "p99_ms": "ms",
    "one_percent_low_fps": "FPS",
}


@dataclass(frozen=True)
class MeasuredRun:
    run: Run
    frames: tuple[Frame, ...]
    metrics: Metrics

    def summary(self) -> dict:
        return {
            "run_id": self.run.manifest.run_id,
            "measured_frames": len(self.frames),
            "metrics": asdict(self.metrics),
            "gpu_metrics": None,
        }


def frame_metrics(frame_times: ArrayLike) -> Metrics:
    times = np.sort(np.asarray(frame_times, dtype=float))
    low_count = (len(times) + 99) // 100
    median, p95, p99 = np.quantile(times, [0.50, 0.95, 0.99], method="linear")
    return Metrics(
        fps=1_000.0 / float(np.mean(times)),
        median_ms=float(median),
        p95_ms=float(p95),
        p99_ms=float(p99),
        one_percent_low_fps=1_000.0 / float(np.mean(times[-low_count:])),
    )


def bootstrap_interval(
    baseline: list[float], candidate: list[float], seed: int
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    baseline_sample = rng.choice(baseline, size=(BOOTSTRAP_RESAMPLES, len(baseline)))
    candidate_sample = rng.choice(candidate, size=(BOOTSTRAP_RESAMPLES, len(candidate)))
    reference = np.median(baseline_sample, axis=1)
    comparison = np.median(candidate_sample, axis=1)
    changes = 100.0 * ((comparison - reference) / reference)
    low, high = np.quantile(changes, [0.025, 0.975], method="linear")
    # Round off floating-point noise before comparing interval bounds to the threshold.
    return round(float(low), PERCENT_DECIMALS), round(float(high), PERCENT_DECIMALS)


def classify(interval: tuple[float, float] | None, threshold_pct: float) -> str:
    if interval is None:
        return "insufficient_data"
    lower, upper = interval
    if lower > threshold_pct:
        return "regression"
    if upper <= threshold_pct:
        return "no_material_regression"
    return "inconclusive"


def aggregate_metrics(
    comparison_id: str, baseline: list[MeasuredRun], candidate: list[MeasuredRun]
) -> dict:
    metrics = {}
    for field in fields(Metrics):
        name = field.name
        a = (
            float(np.median([getattr(run.metrics, name) for run in baseline]))
            if baseline
            else None
        )
        b = (
            float(np.median([getattr(run.metrics, name) for run in candidate]))
            if candidate
            else None
        )
        absolute = b - a if a is not None and b is not None else None
        relative = (
            round(100.0 * (absolute / a), PERCENT_DECIMALS)
            if absolute is not None
            else None
        )
        metrics[name] = {
            "evidence_id": evidence_id("metric", comparison_id, name)
            if absolute is not None
            else None,
            "unit": METRIC_UNITS[name],
            "baseline": a,
            "candidate": b,
            "change_absolute": absolute,
            "change_pct": relative,
        }
    return metrics


def compare_runs(
    runs: list[Run],
    baseline_value: str,
    candidate_value: str,
    axis: Axis = "build_id",
    settings: DecisionSettings = DecisionSettings(),
) -> dict:
    if axis not in ("build_id", "driver"):
        raise ValueError(f"unsupported comparison axis: {axis}")
    if not baseline_value or not candidate_value or baseline_value == candidate_value:
        raise ValueError("baseline and candidate must be distinct, nonempty values")

    matched_fields = tuple(name for name in MATCH_FIELDS if name != axis)
    groups = defaultdict(lambda: {"baseline": [], "candidate": []})
    arms = {baseline_value: "baseline", candidate_value: "candidate"}
    excluded = []

    for run in sorted(runs, key=lambda run: run.manifest.run_id):
        manifest = run.manifest
        arm = arms.get(getattr(manifest, axis))
        if arm is None:
            excluded.append(
                {
                    "run_id": manifest.run_id,
                    "reason": f"{axis} {getattr(manifest, axis)!r} is outside the selection",
                }
            )
            continue
        key = tuple(getattr(manifest, name) for name in matched_fields)
        groups[key][arm].append(run)

    comparisons = []
    for key, group in sorted(groups.items()):
        config = dict(zip(matched_fields, key, strict=True))
        if not group["baseline"] or not group["candidate"]:
            present_arm = "baseline" if group["baseline"] else "candidate"
            absent_arm = "candidate" if present_arm == "baseline" else "baseline"
            excluded.extend(
                {
                    "run_id": run.manifest.run_id,
                    "reason": f"no matching {absent_arm} for the same configuration and protocol",
                    "configuration": config,
                }
                for run in group[present_arm]
            )
            continue

        eligible = {"baseline": [], "candidate": []}
        for arm, arm_runs in group.items():
            for run in arm_runs:
                measured = run.measured_frames
                if len(measured) < settings.min_frames:
                    excluded.append(
                        {
                            "run_id": run.manifest.run_id,
                            "reason": f"{len(measured)} measured frames, minimum is {settings.min_frames}",
                        }
                    )
                    continue
                metrics = frame_metrics([frame.frame_time_ms for frame in measured])
                eligible[arm].append(MeasuredRun(run, measured, metrics))

        baseline, candidate = eligible["baseline"], eligible["candidate"]
        comparison_id = evidence_id(
            "comparison",
            axis,
            baseline_value,
            candidate_value,
            key,
            [run.run.manifest.run_id for run in baseline],
            [run.run.manifest.run_id for run in candidate],
        )
        interval = None
        if min(len(baseline), len(candidate)) >= settings.min_runs:
            interval = bootstrap_interval(
                [run.metrics.p99_ms for run in baseline],
                [run.metrics.p99_ms for run in candidate],
                settings.bootstrap_seed,
            )
        decision = classify(interval, settings.threshold_pct)
        metrics = aggregate_metrics(comparison_id, baseline, candidate)
        comparisons.append(
            {
                "comparison_id": comparison_id,
                "configuration": config,
                "runs": {
                    arm: [run.summary() for run in arm_runs]
                    for arm, arm_runs in eligible.items()
                },
                "metrics": metrics,
                "decision": decision,
                "p99_interval_pct": list(interval) if interval is not None else None,
                "log_evidence": build_log_evidence(
                    candidate, metrics["p99_ms"]["baseline"], decision
                ),
            }
        )

    return {
        "schema_version": 1,
        "axis": axis,
        "baseline": baseline_value,
        "candidate": candidate_value,
        "settings": {**asdict(settings), "bootstrap_resamples": BOOTSTRAP_RESAMPLES},
        "comparisons": comparisons,
        "excluded_runs": sorted(excluded, key=lambda exclusion: exclusion["run_id"]),
    }
