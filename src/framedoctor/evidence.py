"""Find timestamped evidence without changing the numerical detector."""

import json
from collections import defaultdict
from hashlib import sha256
from typing import TYPE_CHECKING

from framedoctor.ingest import Frame, LogEvent

if TYPE_CHECKING:
    from framedoctor.analysis import MeasuredRun

WINDOW_MS = 100.0
SLOW_FACTOR = 1.5
MAX_EXCERPTS = 6


def evidence_id(kind: str, *parts: object) -> str:
    digest = sha256(
        json.dumps(parts, separators=(",", ":"), ensure_ascii=False).encode()
    )
    return f"{kind}-{digest.hexdigest()[:20]}"


def is_shader_event(event: LogEvent) -> bool:
    message = event.message.casefold()
    return (
        "shader" in message or event.service.casefold() == "shader"
    ) and "compil" in message


def spike_excerpt(run_id: str, frame: Frame, events: list[LogEvent]) -> dict:
    nearest = sorted(
        events,
        key=lambda event: (
            not is_shader_event(event),
            abs(event.elapsed_ms - frame.elapsed_ms),
            event.event_id,
        ),
    )
    return {
        "evidence_id": evidence_id("frame", run_id, frame.frame_index),
        "run_id": run_id,
        "frame_index": frame.frame_index,
        "elapsed_ms": frame.elapsed_ms,
        "frame_time_ms": frame.frame_time_ms,
        "events": [
            {
                **event.model_dump(),
                "offset_ms": event.elapsed_ms - frame.elapsed_ms,
                "evidence_id": evidence_id("log", run_id, event.event_id),
                "shader_compilation": is_shader_event(event),
            }
            for event in nearest[:3]
        ],
    }


def build_log_evidence(
    candidate: list["MeasuredRun"], baseline_p99: float | None, decision: str
) -> dict:
    slow_threshold = baseline_p99 * SLOW_FACTOR if baseline_p99 is not None else None
    counts = {
        "slow": {"windows": 0, "shader_windows": 0},
        "ordinary": {"windows": 0, "shader_windows": 0},
    }
    excerpts = []
    logged_runs = []
    missing_logs = []

    for measured in candidate:
        run = measured.run
        run_id = run.manifest.run_id
        if run.logs is None:
            missing_logs.append(run_id)
        else:
            logged_runs.append(run_id)
        if slow_threshold is None:
            continue

        warmup = run.manifest.warmup_ms
        full_windows = int(run.manifest.measurement_ms // WINDOW_MS)
        window_frames: dict[int, Frame] = {}
        window_events: dict[int, list[LogEvent]] = defaultdict(list)

        for frame in measured.frames:
            window = int((frame.elapsed_ms - warmup) // WINDOW_MS)
            longest = window_frames.get(window)
            if longest is None or frame.frame_time_ms > longest.frame_time_ms:
                window_frames[window] = frame
        for event in run.logs or ():
            if warmup <= event.elapsed_ms < run.manifest.measurement_end_ms:
                window = int((event.elapsed_ms - warmup) // WINDOW_MS)
                window_events[window].append(event)

        run_excerpts = []
        for window, frame in window_frames.items():
            slow = frame.frame_time_ms >= slow_threshold
            events = window_events.get(window, [])
            has_shader = any(is_shader_event(event) for event in events)
            if run.logs is not None and window < full_windows:
                window_counts = counts["slow" if slow else "ordinary"]
                window_counts["windows"] += 1
                window_counts["shader_windows"] += has_shader
            if slow:
                run_excerpts.append(
                    (not has_shader, -frame.frame_time_ms, frame, events)
                )
        if run_excerpts:
            _, _, frame, events = min(run_excerpts, key=lambda item: item[:2])
            excerpts.append(spike_excerpt(run_id, frame, events))

    excerpts.sort(
        key=lambda excerpt: not any(e["shader_compilation"] for e in excerpt["events"])
    )
    excerpts = excerpts[:MAX_EXCERPTS]
    for values in counts.values():
        values["rate_pct"] = (
            100.0 * values["shader_windows"] / values["windows"]
            if values["windows"]
            else None
        )
    slow_rate, ordinary_rate = (
        counts[name]["rate_pct"] for name in ("slow", "ordinary")
    )
    has_citation = any(
        event["shader_compilation"]
        for excerpt in excerpts
        for event in excerpt["events"]
    )

    if decision != "regression":
        diagnosis, next_experiment = (
            "No diagnostic hypothesis issued for this decision.",
            None,
        )
    elif (
        slow_rate is not None
        and ordinary_rate is not None
        and slow_rate > ordinary_rate
        and has_citation
    ):
        diagnosis = "Shader compilation is a candidate explanation. The timestamps support an association."
        next_experiment = (
            "Rerun the same builds with a warmed shader cache and compare p99."
        )
    else:
        diagnosis = "Cause uncertain. The available logs give insufficient evidence for a hypothesis."
        next_experiment = "Capture timestamped shader compilation events alongside a repeat of the comparison."

    return {
        "window_ms": WINDOW_MS,
        "slow_frame_threshold_ms": slow_threshold,
        "candidate_runs_with_logs": logged_runs,
        "candidate_runs_missing_logs": missing_logs,
        "window_counts": counts,
        "excerpts": excerpts,
        "diagnosis": diagnosis,
        "next_experiment": next_experiment,
    }
