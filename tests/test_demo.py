import json
from dataclasses import replace

from framedoctor.analysis import compare_runs
from framedoctor.cli import main
from framedoctor.ingest import load_dataset


def test_offline_demo(tmp_path):
    dataset = tmp_path / "demo"
    output = tmp_path / "reports"
    compare = [
        "compare",
        str(dataset),
        "--baseline",
        "A",
        "--candidate",
        "B",
        "--output",
        str(output),
    ]

    assert main(["generate", str(dataset), "--seed", "42"]) == 0
    assert main(compare) == 0
    original = (output / "report.json").read_bytes()
    report = json.loads(original)
    affected, control = report["comparisons"]

    assert affected["configuration"]["source_type"] == "simulated_game"
    assert affected["decision"] == "regression"
    assert len(affected["runs"]["baseline"]) == len(affected["runs"]["candidate"]) == 12
    assert affected["metrics"]["p99_ms"]["change_pct"] > 50
    assert -10 < affected["metrics"]["fps"]["change_pct"] < 0
    assert control["decision"] == "no_material_regression"
    assert abs(control["metrics"]["p99_ms"]["change_pct"]) < 5
    assert not report["excluded_runs"]

    evidence = affected["log_evidence"]
    assert (
        evidence["window_counts"]["slow"]["rate_pct"]
        > evidence["window_counts"]["ordinary"]["rate_pct"]
    )
    assert "warmed shader cache" in evidence["next_experiment"]
    [first, *_] = evidence["excerpts"]
    assert any(
        event["shader_compilation"] and abs(event["offset_ms"]) < 100
        for event in first["events"]
    )
    rendered = (output / "report.md").read_text()
    assert "Synthetic game telemetry" in rendered
    assert first["evidence_id"] in rendered
    assert first["events"][0]["evidence_id"] in rendered

    for path in (dataset / "runs").glob("*/logs.jsonl"):
        path.unlink()
    assert main(compare) == 0
    without_logs, _ = json.loads((output / "report.json").read_bytes())["comparisons"]
    for key in ("decision", "p99_interval_pct", "metrics"):
        assert without_logs[key] == affected[key]
    assert "Cause uncertain" in without_logs["log_evidence"]["diagnosis"]
    assert without_logs["log_evidence"]["excerpts"]
    assert without_logs["log_evidence"]["window_counts"]["slow"]["rate_pct"] is None

    assert main(["generate", str(dataset), "--seed", "42"]) == 0
    assert main(compare) == 0
    assert (output / "report.json").read_bytes() == original

    runs = load_dataset(dataset)
    missing_one = replace(runs[12], logs=None)
    partial, _ = compare_runs([*runs[:12], missing_one, *runs[13:]], "A", "B")[
        "comparisons"
    ]
    assert partial["metrics"] == affected["metrics"]
    assert len(partial["log_evidence"]["candidate_runs_missing_logs"]) == 1
