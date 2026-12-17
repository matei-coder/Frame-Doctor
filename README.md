# FrameDoctor

FrameDoctor compares game build performance across matched hardware configurations. Its local synthetic demo measures frame-time tails, reports uncertainty across independent runs, and links slow frames to timestamped log evidence.

## Run the offline demo

Use Python 3.11 or newer, uv, and Make.

```sh
make setup
UV_OFFLINE=1 make test demo
```

Setup installs the dependencies from `uv.lock`. The demo generates 48 independent synthetic game runs in `fixtures/demo`, 12 per build and simulated GPU profile. It writes `artifacts/report.md` and `artifacts/report.json`. Set `DEMO_SEED`, `DEMO_DIR`, or `ARTIFACT_DIR` on the Make command to choose a seed or destination. Use a dedicated demo directory for generated data.

## Compare runs

```sh
uv run --offline --no-sync framedoctor compare fixtures/demo \
  --baseline A --candidate B --output artifacts
```

The build comparison matches by scene, CPU, GPU, OS, driver, resolution, settings hash, source type, protocol, and both capture durations. With `--axis driver`, the build is held fixed and each matched build gets its own comparison. Choose a measurement protocol identifier that represents the same capture procedure, power mode and other settings across runs. Use independent captures for each run ID. The report lists runs with an unselected axis value, runs with no matching configuration, and runs below the measured-frame minimum.

The defaults are 10 runs per arm and 2,000 measured frames per run. Set `--min-runs`, `--min-frames`, `--threshold-pct`, or `--bootstrap-seed` to change the decision settings. Calibrate these defaults with repeated captures on real hardware before using them as release gates.

- Frames count if their start timestamp is within `[warmup_ms, warmup_ms + measurement_ms)`. Timestamps use the run-relative clock.
- FPS is 1,000 divided by the mean frame duration in milliseconds. Median, p95 and p99 use linear interpolation at sorted rank `(N − 1) × q`, starting from zero. The 1% low is 1,000 divided by the mean duration of the slowest `ceil(0.01 × N)` frames.
- Each arm summarizes its runs by the median of each run metric. Primary change is `100 × (candidate median p99 / baseline median p99 − 1)`. The 95% interval takes the linearly interpolated 2.5th and 97.5th percentiles of 5,000 bootstrap changes. Each arm is resampled separately with replacement using whole runs.
- The result is `insufficient_data` below the eligible run minimum, `regression` when the lower interval bound exceeds +10%, `no_material_regression` when the upper bound is at most +10%, and `inconclusive` otherwise. Interval bounds are rounded to 12 decimal places in percentage points before classification. Secondary metrics are descriptive.
- Log frequencies use full, nonoverlapping 100 ms candidate windows containing frames on runs with logs. A slow window contains a measured frame of at least 1.5 times the baseline median p99. The report counts windows with a shader-compilation event and cites slow frames and nearby entries from the same window. This association can motivate a warm-cache experiment. Missing logs and unavailable GPU counters are marked unknown. Remove `logs.jsonl` from a copy of the demo and rerun the comparison to see the same numerical decision with an uncertain diagnosis.

## Import a game CSV

Create a version 1 manifest, for example `capture-manifest.json`. Replace the configuration and duration fields with the actual capture settings.

```json
{
  "schema_version": 1,
  "run_id": "courtyard-a-01",
  "build_id": "A",
  "scene": "Courtyard",
  "resolution": "1920x1080",
  "settings_hash": "example-high-v1",
  "cpu": "Example CPU",
  "gpu": "Example GPU",
  "os": "Example OS",
  "driver": "example-driver-1",
  "source_type": "real_game",
  "measurement_protocol": "fixed-courtyard-pass-v1",
  "warmup_ms": 1000,
  "measurement_ms": 24000
}
```

For a CSV with columns `FrameNumber`, `SinceStartSeconds` and `FrameDurationUs`, map each explicitly.

```sh
uv run --offline --no-sync framedoctor import-csv captures \
  --manifest capture-manifest.json --csv capture.csv \
  --index-column FrameNumber --elapsed-column SinceStartSeconds --elapsed-unit s \
  --duration-column FrameDurationUs --duration-unit us
```

The importer writes `captures/runs/courtyard-a-01/manifest.json` and `frames.csv`. The canonical CSV header is `frame_index,elapsed_ms,frame_time_ms`. Indices must be unique nonnegative integers, frame timestamps must be strictly increasing, and durations must be finite and positive. Optionally add `logs.jsonl` in the same directory with one object per line containing `event_id`, `run_id`, `elapsed_ms`, `service`, `level` and `message`. Sort events by timestamp and use the same run clock as the frames. Synthetic game manifests use `source_type: simulated_game` and include an integer `seed`. CPU microbenchmark ingestion is planned for M7.
