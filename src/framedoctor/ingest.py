"""Load and validate run manifests, frame traces and optional logs."""

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

NonEmpty = Annotated[str, Field(min_length=1)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
UNITS_TO_MS = {"ns": 0.000001, "us": 0.001, "ms": 1.0, "s": 1_000.0}


class DataError(ValueError):
    """Invalid or inconsistent input data."""


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: Literal[1]
    run_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")]
    build_id: NonEmpty
    scene: NonEmpty
    resolution: NonEmpty
    settings_hash: NonEmpty
    cpu: NonEmpty
    gpu: NonEmpty
    os: NonEmpty
    driver: NonEmpty
    source_type: Literal["simulated_game", "real_game"]
    measurement_protocol: NonEmpty
    warmup_ms: NonNegative
    measurement_ms: Positive
    seed: Annotated[int, Field(ge=0)] | None = None

    @property
    def measurement_end_ms(self) -> float:
        return self.warmup_ms + self.measurement_ms

    @model_validator(mode="after")
    def validate_measurement(self):
        if (
            not math.isfinite(self.measurement_end_ms)
            or self.measurement_end_ms <= self.warmup_ms
        ):
            raise ValueError(
                "the measurement end must be finite and greater than warmup_ms"
            )
        if self.source_type == "simulated_game" and self.seed is None:
            raise ValueError("simulated_game runs require a seed")
        return self


class LogEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    event_id: NonEmpty
    run_id: NonEmpty
    elapsed_ms: NonNegative
    service: NonEmpty
    level: NonEmpty
    message: NonEmpty


@dataclass(frozen=True)
class Frame:
    frame_index: int
    elapsed_ms: float
    frame_time_ms: float


@dataclass(frozen=True)
class FrameMapping:
    frame_index: str = "frame_index"
    elapsed: str = "elapsed_ms"
    duration: str = "frame_time_ms"
    elapsed_unit: str = "ms"
    duration_unit: str = "ms"


@dataclass(frozen=True)
class Run:
    manifest: Manifest
    frames: tuple[Frame, ...]
    logs: tuple[LogEvent, ...] | None

    @property
    def measured_frames(self) -> tuple[Frame, ...]:
        start = self.manifest.warmup_ms
        end = self.manifest.measurement_end_ms
        return tuple(frame for frame in self.frames if start <= frame.elapsed_ms < end)


def read_manifest(path: Path) -> Manifest:
    try:
        return Manifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValidationError, UnicodeError) as exc:
        raise DataError(f"{path}:row 1: {exc}") from exc


def read_frames(
    path: Path, mapping: FrameMapping = FrameMapping()
) -> tuple[Frame, ...]:
    columns = (mapping.frame_index, mapping.elapsed, mapping.duration)
    elapsed_scale = UNITS_TO_MS[mapping.elapsed_unit]
    duration_scale = UNITS_TO_MS[mapping.duration_unit]
    frames = []
    indices = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader, [])
            if len(set(columns)) != len(columns):
                raise ValueError("mapped columns must be distinct")
            if len(set(header)) != len(header):
                raise ValueError("duplicate column names")
            missing = set(columns) - set(header)
            if missing:
                raise ValueError(f"missing columns: {', '.join(sorted(missing))}")
            index_col, elapsed_col, duration_col = (
                header.index(name) for name in columns
            )
            for row in reader:
                if len(row) != len(header):
                    raise ValueError(f"expected {len(header)} columns, got {len(row)}")
                index = int(row[index_col])
                elapsed = float(row[elapsed_col]) * elapsed_scale
                duration = float(row[duration_col]) * duration_scale
                if index < 0 or index in indices:
                    raise ValueError(f"negative or duplicate frame_index: {index}")
                if not math.isfinite(elapsed) or elapsed < 0:
                    raise ValueError("elapsed_ms must be finite and nonnegative")
                if frames and elapsed <= frames[-1].elapsed_ms:
                    raise ValueError("elapsed_ms must be strictly increasing")
                if not math.isfinite(duration) or duration <= 0:
                    raise ValueError("frame_time_ms must be finite and positive")
                indices.add(index)
                frames.append(Frame(index, elapsed, duration))
        except (ValueError, csv.Error) as exc:
            raise DataError(f"{path}:row {max(1, reader.line_num)}: {exc}") from exc
    return tuple(frames)


def read_logs(path: Path, run_id: str) -> tuple[LogEvent, ...] | None:
    try:
        stream = path.open(encoding="utf-8")
    except FileNotFoundError:
        return None
    events = []
    seen = set()
    with stream:
        for row, line in enumerate(stream, start=1):
            try:
                event = LogEvent.model_validate_json(line)
                if event.run_id != run_id:
                    raise ValueError(
                        f"expected run_id {run_id!r}, got {event.run_id!r}"
                    )
                if event.event_id in seen:
                    raise ValueError(f"duplicate event_id: {event.event_id}")
                if events and event.elapsed_ms < events[-1].elapsed_ms:
                    raise ValueError("elapsed_ms must be nondecreasing")
            except ValueError as exc:
                raise DataError(f"{path}:row {row}: {exc}") from exc
            seen.add(event.event_id)
            events.append(event)
    return tuple(events)


def load_dataset(dataset: Path) -> list[Run]:
    run_paths = sorted(path for path in (dataset / "runs").iterdir() if path.is_dir())
    if not run_paths:
        raise DataError(f"{dataset / 'runs'}: no run directories found")
    runs = []
    seen = set()
    for path in run_paths:
        manifest = read_manifest(path / "manifest.json")
        if manifest.run_id in seen:
            raise DataError(
                f"{path / 'manifest.json'}:row 1: duplicate run_id {manifest.run_id}"
            )
        seen.add(manifest.run_id)
        runs.append(
            Run(
                manifest,
                read_frames(path / "frames.csv"),
                read_logs(path / "logs.jsonl", manifest.run_id),
            )
        )
    return runs


def write_run(path: Path, run: Run) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "manifest.json").write_text(
        run.manifest.model_dump_json(indent=2, exclude_none=True) + "\n",
        encoding="utf-8",
    )
    with (path / "frames.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["frame_index", "elapsed_ms", "frame_time_ms"])
        writer.writerows(
            (f.frame_index, f.elapsed_ms, f.frame_time_ms) for f in run.frames
        )
    if run.logs is not None:
        with (path / "logs.jsonl").open("w", encoding="utf-8") as stream:
            for event in run.logs:
                stream.write(event.model_dump_json() + "\n")


def import_run(
    dataset: Path, manifest_path: Path, csv_path: Path, mapping: FrameMapping
) -> Path:
    manifest = read_manifest(manifest_path)
    frames = read_frames(csv_path, mapping)
    destination = dataset / "runs" / manifest.run_id
    if destination.exists() or destination.is_symlink():
        raise DataError(f"{destination}: run directory already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dataset) as temporary:
        staged = Path(temporary) / "run"
        write_run(staged, Run(manifest, frames, None))
        staged.rename(destination)
    return destination


def json_text(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
