"""Render deterministic JSON and Markdown using the same measurements."""

from html import escape
from pathlib import Path

from framedoctor.ingest import json_text

METRIC_NAMES = {
    "fps": "Average FPS",
    "median_ms": "Median frame time",
    "p95_ms": "p95 frame time",
    "p99_ms": "p99 frame time",
    "one_percent_low_fps": "1% low FPS",
}
SOURCE_NAMES = {
    "simulated_game": "Synthetic game telemetry",
    "real_game": "Real game capture",
}
CONFIG_LABELS = {
    "build_id": "Build ID",
    "driver": "Driver",
    "resolution": "Resolution",
    "settings_hash": "Settings hash",
    "cpu": "CPU",
    "os": "OS",
    "measurement_protocol": "Measurement protocol",
}


def md_text(value: str) -> str:
    escaped = escape(" ".join(value.splitlines()))
    for character in "\\`*_{}[]|":
        escaped = escaped.replace(character, "\\" + character)
    return escaped


def formatted(value: float | None, unit: str, signed: bool = False) -> str:
    if value is None:
        return "—"
    precision = ".3g" if 0 < abs(value) < 0.005 else ".2f"
    text = format(value, f"+{precision}" if signed else precision)
    return text + ("%" if unit == "%" else f" {unit}")


def render_markdown(report: dict) -> str:
    settings = report["settings"]
    axis = report["axis"]
    baseline = md_text(report["baseline"])
    candidate = md_text(report["candidate"])
    lines = [
        "# FrameDoctor comparison",
        "",
        f"Comparison by `{axis}` from **{baseline}** to **{candidate}**.",
        "",
        f"Primary endpoint is p99 frame time. Material increase threshold is "
        f"{settings['threshold_pct']:+g}%. Minimums are {settings['min_runs']} runs per arm "
        f"and {settings['min_frames']:,} measured frames per run.",
        f"The 95% percentile interval uses {settings['bootstrap_resamples']:,} bootstrap "
        f"resamples of independent runs per arm and seed {settings['bootstrap_seed']}.",
        "Frame quantiles use linear interpolation. Group values are medians of run metrics.",
        "Thresholds require calibration with repeated measurements on real hardware.",
        "",
    ]
    if not report["comparisons"]:
        lines += ["No matching configurations for the selected comparison.", ""]
    for comparison in report["comparisons"]:
        config = comparison["configuration"]
        source = SOURCE_NAMES[config["source_type"]]
        counts = {arm: len(results) for arm, results in comparison["runs"].items()}
        lines += [
            f"## {md_text(config['gpu'])} · {md_text(config['scene'])}",
            "",
            f"**{source}** · `{comparison['comparison_id']}`",
            "",
            f"**{comparison['decision']}** · {counts['baseline']} baseline runs and "
            f"{counts['candidate']} candidate runs.",
            "GPU counters are unknown.",
            "",
        ]
        for key, label in CONFIG_LABELS.items():
            if key in config:
                lines += [f"- {label} — {md_text(config[key])}"]
        lines += [
            f"- Warmup {config['warmup_ms']:g} ms · measurement {config['measurement_ms']:g} ms",
            "",
        ]
        interval = comparison["p99_interval_pct"]
        if interval is None:
            lines += ["95% interval unavailable with the eligible run counts.", ""]
        else:
            lower, upper = (formatted(bound, "%", signed=True) for bound in interval)
            lines += [f"**95% interval for p99 change** [{lower}, {upper}]", ""]
        lines += [
            f"| Metric | {baseline} | {candidate} | Absolute change | Relative change | Evidence |",
            "| --- | ---: | ---: | ---: | ---: | --- |",
        ]
        for name, row in comparison["metrics"].items():
            unit = row["unit"]
            a = formatted(row["baseline"], unit)
            b = formatted(row["candidate"], unit)
            delta = formatted(row["change_absolute"], unit, signed=True)
            relative = formatted(row["change_pct"], "%", signed=True)
            evidence = f"`{row['evidence_id']}`" if row["evidence_id"] else "—"
            lines += [
                f"| {METRIC_NAMES[name]} | {a} | {b} | {delta} | {relative} | {evidence} |"
            ]
        lines += ["", *render_evidence(comparison["log_evidence"]), ""]

    if report["excluded_runs"]:
        lines += ["## Excluded runs", ""]
        for exclusion in report["excluded_runs"]:
            reason = md_text(exclusion["reason"])
            config = exclusion.get("configuration")
            if config:
                details = ", ".join(f"{key}={value}" for key, value in config.items())
                reason += f" ({md_text(details)})"
            lines += [f"- `{exclusion['run_id']}` — {reason}"]
        lines.append("")
    return "\n".join(lines)


def render_evidence(evidence: dict) -> list[str]:
    logged = len(evidence["candidate_runs_with_logs"])
    missing = len(evidence["candidate_runs_missing_logs"])
    lines = [
        "### Log evidence",
        "",
        f"Candidate log coverage is {logged}/{logged + missing} eligible runs.",
        evidence["diagnosis"],
    ]
    if evidence["next_experiment"]:
        lines += [f"**Next experiment** — {evidence['next_experiment']}"]
    if not logged:
        lines += ["Shader compilation event frequency is unknown."]
    else:
        threshold = evidence["slow_frame_threshold_ms"]
        if threshold is not None:
            lines += [
                f"Shader compilation event frequency in {evidence['window_ms']:g} ms windows. "
                f"Slow windows contain a frame of at least {threshold:.2f} ms.",
                "",
            ]
            for name, counts in evidence["window_counts"].items():
                rate = formatted(counts["rate_pct"], "%")
                lines += [
                    f"- {name.capitalize()} windows with an event — "
                    f"{counts['shader_windows']}/{counts['windows']} ({rate})"
                ]
        else:
            lines += [
                "Shader compilation event frequency is unknown without an eligible baseline."
            ]
    if evidence["excerpts"]:
        lines.append("")
    for excerpt in evidence["excerpts"]:
        lines += [
            f"- `{excerpt['evidence_id']}` · run `{excerpt['run_id']}`, frame "
            f"{excerpt['frame_index']} at {excerpt['elapsed_ms']:.3f} ms took "
            f"{excerpt['frame_time_ms']:.2f} ms."
        ]
        for event in excerpt["events"]:
            lines += [
                f"  - `{event['evidence_id']}` at {event['elapsed_ms']:.3f} ms "
                f"({event['offset_ms']:+.3f} ms) · {md_text(event['service'])} · "
                f"{md_text(event['message'])}"
            ]
    return lines


def write_report(output: Path, report: dict) -> None:
    json_report = json_text(report)
    md_report = render_markdown(report)
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json_report, encoding="utf-8")
    (output / "report.md").write_text(md_report, encoding="utf-8")
