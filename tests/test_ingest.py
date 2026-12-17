import json

import pytest

from framedoctor.cli import main
from framedoctor.ingest import (
    DataError,
    load_dataset,
    read_frames,
    read_logs,
    read_manifest,
)

MANIFEST = {
    "schema_version": 1,
    "run_id": "capture-1",
    "build_id": "A",
    "scene": "Courtyard",
    "resolution": "1920x1080",
    "settings_hash": "high",
    "cpu": "Example CPU",
    "gpu": "Example GPU",
    "os": "Example OS",
    "driver": "d1",
    "source_type": "real_game",
    "measurement_protocol": "v1",
    "warmup_ms": 1000.0,
    "measurement_ms": 1000.0,
}


@pytest.mark.parametrize(
    ("row", "error"),
    [
        ("1,10,NaN", "frame_time_ms"),
        ("1,10,Inf", "frame_time_ms"),
        ("1,10,0", "frame_time_ms"),
        ("0,10,10", "duplicate frame_index"),
        ("1,NaN,10", "elapsed_ms"),
        ("1,-1,10", "elapsed_ms"),
        ("1,0,10", "strictly increasing"),
        ("1,10", "expected 3 columns"),
    ],
)
def test_invalid_csv_includes_path_and_row(tmp_path, row, error):
    path = tmp_path / "frames.csv"
    path.write_text(f"frame_index,elapsed_ms,frame_time_ms\n0,0,10\n{row}\n")

    with pytest.raises(DataError, match=rf"frames\.csv:row 3: .*{error}"):
        read_frames(path)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"warmup_ms": -1},
        {"measurement_ms": 0},
        {"measurement_ms": float("nan")},
    ],
)
def test_invalid_manifest_includes_path_and_row(tmp_path, change):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(MANIFEST | change))

    with pytest.raises(DataError, match=r"manifest\.json:row 1"):
        read_manifest(path)


def test_unordered_logs_and_missing_logs(tmp_path):
    path = tmp_path / "logs.jsonl"
    event = {
        "event_id": "e1",
        "run_id": "capture-1",
        "elapsed_ms": 10.0,
        "service": "shader",
        "level": "INFO",
        "message": "Test message",
    }
    assert read_logs(path, "capture-1") is None
    earlier = event | {"event_id": "e2", "elapsed_ms": 9.0}
    path.write_text(f"{json.dumps(event)}\n{json.dumps(earlier)}\n")

    with pytest.raises(DataError, match=r"logs\.jsonl:row 2: .*nondecreasing"):
        read_logs(path, "capture-1")


def test_csv_import_with_explicit_units(tmp_path):
    manifest = tmp_path / "manifest.json"
    csv = tmp_path / "capture.csv"
    dataset = tmp_path / "dataset"
    manifest.write_text(json.dumps(MANIFEST))
    csv.write_text(
        "Counter,TimeSeconds,RenderUs,Other\n11,1.001,8400,test\n12,1.010,9000,test\n"
    )
    args = [
        "import-csv",
        str(dataset),
        "--manifest",
        str(manifest),
        "--csv",
        str(csv),
        "--index-column",
        "Counter",
        "--elapsed-column",
        "TimeSeconds",
        "--elapsed-unit",
        "s",
        "--duration-column",
        "RenderUs",
        "--duration-unit",
        "us",
    ]

    assert main(args) == 0
    [run] = load_dataset(dataset)
    assert run.manifest.source_type == "real_game"
    assert run.logs is None
    assert run.frames[0].frame_index == 11
    assert run.frames[0].elapsed_ms == pytest.approx(1001.0)
    assert run.frames[0].frame_time_ms == pytest.approx(8.4)
    with pytest.raises(SystemExit) as exc_info:
        main(args)
    assert exc_info.value.code == 2
