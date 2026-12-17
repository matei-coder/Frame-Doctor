import numpy as np

from framedoctor.analysis import frame_metrics


def test_constant_frame_trace():
    metrics = frame_metrics(np.full(2_000, 10.0))

    assert metrics.fps == metrics.one_percent_low_fps == 100.0
    assert metrics.median_ms == metrics.p95_ms == metrics.p99_ms == 10.0


def test_linear_quantiles_and_slowest_ceil_one_percent():
    trace = np.array([10.0] * 99 + [20.0, 30.0])

    metrics = frame_metrics(trace)

    assert metrics.fps == 1000 / np.mean(trace)
    assert metrics.median_ms == metrics.p95_ms == 10.0
    assert metrics.p99_ms == 20.0
    assert metrics.one_percent_low_fps == 40.0
