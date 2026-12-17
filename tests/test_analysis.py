import pytest

from framedoctor.analysis import (
    DecisionSettings,
    bootstrap_interval,
    classify,
    compare_runs,
)
from framedoctor.ingest import Frame, Manifest, Run


def make_run(run_id, build="A", driver="d1", count=5, frame_ms=10.0, **changes):
    values = {
        "schema_version": 1,
        "run_id": run_id,
        "build_id": build,
        "scene": "Courtyard",
        "resolution": "1920x1080",
        "settings_hash": "high",
        "cpu": "CPU",
        "gpu": "GPU",
        "os": "OS",
        "driver": driver,
        "source_type": "real_game",
        "measurement_protocol": "v1",
        "warmup_ms": 100.0,
        "measurement_ms": 1_000.0,
    }
    frames = (
        (Frame(0, 0.0, 500.0),)
        + tuple(
            Frame(index + 1, 100.0 + index * 10, frame_ms) for index in range(count)
        )
        + (Frame(count + 1, 1_100.0, 500.0),)
    )
    return Run(Manifest(**(values | changes)), frames, None)


def test_noisy_borderline_interval_resamples_independent_runs():
    baseline = [10.0] * 12
    candidate = [
        10.0 + value / 10 for value in (0, 1, 3, 5, 6, 8, 12, 14, 15, 17, 19, 20)
    ]
    interval = bootstrap_interval(baseline, candidate, seed=17)

    assert interval == bootstrap_interval(baseline, candidate, seed=17)
    assert interval[0] < 10 < interval[1]
    assert classify(interval, 10.0) == "inconclusive"


@pytest.mark.parametrize(
    ("interval", "decision"),
    [
        (None, "insufficient_data"),
        ((10.00001, 11.0), "regression"),
        ((10.0, 11.0), "inconclusive"),
        ((8.0, 10.0), "no_material_regression"),
        ((10.0, 10.0), "no_material_regression"),
    ],
)
def test_exact_threshold_boundaries(interval, decision):
    assert classify(interval, 10.0) == decision


@pytest.mark.parametrize(("baseline", "candidate"), [(10.0, 11.0), (0.3, 0.33)])
def test_constant_exact_threshold_through_comparison(baseline, candidate):
    runs = [
        make_run("a", frame_ms=baseline),
        make_run("b", build="B", frame_ms=candidate),
    ]
    comparison = compare_runs(runs, "A", "B", settings=DecisionSettings(1, 5))[
        "comparisons"
    ][0]

    assert comparison["p99_interval_pct"] == [10.0, 10.0]
    assert comparison["decision"] == "no_material_regression"
    assert comparison["metrics"]["p99_ms"]["baseline"] == baseline
    assert comparison["runs"]["baseline"][0]["measured_frames"] == 5


def test_insufficient_runs_and_frames():
    runs = [
        make_run("a1"),
        make_run("a2", count=4),
        make_run("b1", "B", frame_ms=15),
        make_run("b2", "B", frame_ms=15),
        make_run("c1", "C"),
    ]
    report = compare_runs(runs, "A", "B", settings=DecisionSettings(2, 5))
    result = report["comparisons"][0]

    assert result["decision"] == "insufficient_data"
    assert result["p99_interval_pct"] is None
    assert result["metrics"]["p99_ms"]["change_pct"] == 50.0
    assert result["log_evidence"]["candidate_runs_missing_logs"] == ["b1", "b2"]
    assert report["excluded_runs"] == [
        {"run_id": "a2", "reason": "4 measured frames, minimum is 5"},
        {"run_id": "c1", "reason": "build_id 'C' is outside the selection"},
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"driver": "d2"},
        {"scene": "Interior"},
        {"resolution": "2560x1440"},
        {"settings_hash": "low"},
        {"cpu": "Different CPU"},
        {"gpu": "Different GPU"},
        {"os": "Different OS"},
        {"source_type": "simulated_game", "seed": 1},
        {"measurement_protocol": "v2"},
        {"warmup_ms": 110.0},
        {"measurement_ms": 2_000.0},
    ],
)
def test_build_comparison_excludes_mismatched_configurations(change):
    runs = [make_run("a"), make_run("b", build="B", **change)]
    report = compare_runs(runs, "A", "B")

    assert report["comparisons"] == []
    assert [entry["run_id"] for entry in report["excluded_runs"]] == ["a", "b"]
    assert all("no matching" in entry["reason"] for entry in report["excluded_runs"])


def test_driver_comparison_holds_build_fixed():
    runs = [
        make_run("a1", build="A", driver="d1"),
        make_run("a2", build="A", driver="d2"),
        make_run("b1", build="B", driver="d1"),
        make_run("c1", build="C", driver="d2"),
    ]
    report = compare_runs(
        runs, "d1", "d2", axis="driver", settings=DecisionSettings(1, 5)
    )

    [comparison] = report["comparisons"]
    assert comparison["configuration"]["build_id"] == "A"
    assert comparison["decision"] == "no_material_regression"
    assert [entry["run_id"] for entry in report["excluded_runs"]] == ["b1", "c1"]
