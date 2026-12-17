# FrameDoctor progress

## M1 and M2 complete

- Initialized the Python package, locked the dependencies, and added the CLI, fixture generator, Make targets and GitHub Actions workflow.
- Implemented version 1 manifests, CSV column and unit mapping, timestamped JSONL logs, row-level validation, and warmup exclusion.
- Added per-run FPS, linear frame-time quantiles and 1% low FPS. The report aggregates by the median across runs and includes signed changes.
- Matched builds by configuration and measurement protocol. Driver comparisons hold the build fixed. The report lists excluded runs and reasons.
- Added the run-level bootstrap, configurable limits, decision states, stable evidence IDs, and a deterministic diagnosis with or without logs.

## Checks

Both environments were installed from `uv.lock`. The two offline demos started from fresh output directories on macOS ARM64. Each environment passed all 38 tests, including the 10 ms trace, warmup boundaries, exact decision thresholds, a noisy borderline case, insufficient data, driver and configuration mismatches, and the mapped CSV import. Ruff lint, Ruff formatting, and the offline lockfile check passed.

The affected profile passed the demo acceptance criteria. The reports generated on Python 3.11.18 and 3.14.6 matched byte for byte.

| Synthetic profile | Average FPS A → B | p99 A → B | p99 change, 95% interval | Decision |
| --- | ---: | ---: | --- | --- |
| Simulated GPU X | 124.65 → 119.41 (−4.20%) | 8.44 → 24.97 ms | +195.95% [+195.04%, +197.84%] | `regression` |
| Simulated GPU Y | 125.05 → 125.12 (+0.05%) | 8.42 → 8.41 ms | −0.19% [−0.62%, +0.48%] | `no_material_regression` |

On GPU X, 177 of 316 slow windows and 15 of 2,564 ordinary windows had a shader compilation event. One cited event started 1.000 ms before a 26.89 ms frame. Removing the logs preserved the numerical decision and made the diagnosis uncertain. Regenerating with the same seed restored the original JSON byte for byte.

## Verification commands

```sh
env UV_CACHE_DIR=.uv-cache .bootstrap/bin/uv lock --default-index https://pypi.org/simple
env UV_CACHE_DIR=.uv-cache make setup UV=.bootstrap/bin/uv
env UV_CACHE_DIR=.uv-cache UV_PROJECT_ENVIRONMENT=.bootstrap/venv311 UV_PYTHON=.bootstrap/bin/python3.11 make setup
env UV_CACHE_DIR=.uv-cache .bootstrap/bin/uv run --offline --no-sync ruff format --check .
env UV_CACHE_DIR=.uv-cache .bootstrap/bin/uv run --offline --no-sync ruff check .
env UV_CACHE_DIR=.uv-cache .bootstrap/bin/uv lock --offline --check
env UV_CACHE_DIR=.uv-cache UV_OFFLINE=1 make test demo
env UV_CACHE_DIR=.uv-cache UV_PROJECT_ENVIRONMENT=.bootstrap/venv311 UV_PYTHON=.bootstrap/bin/python3.11 UV_OFFLINE=1 make test demo DEMO_DIR=/private/tmp/framedoctor-py311.UPv6c7Xn/fixtures ARTIFACT_DIR=/private/tmp/framedoctor-py311.UPv6c7Xn/artifacts
cmp artifacts/report.json /private/tmp/framedoctor-py311.UPv6c7Xn/artifacts/report.json
cmp artifacts/report.md /private/tmp/framedoctor-py311.UPv6c7Xn/artifacts/report.md
```

## Assumptions and outstanding work

- The demo uses a synthetic capture seed of 42 and a bootstrap seed of 17. GPU counters are unavailable in these traces.
- Log evidence uses nonoverlapping 100 ms windows with a slow-frame cutoff of 1.5 times the baseline median p99. The association motivates a warm shader-cache rerun.
- Real-game validation and calibration of release thresholds are pending. The GitHub Actions workflow is configured and awaits its first hosted run.

## Next milestone

M3 adds SQLite persistence, frame-file checksums and a read-only MCP server using the CLI analysis code.
