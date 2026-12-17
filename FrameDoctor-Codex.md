# FrameDoctor | Codex implementation plan

## Start here

Build a tool for a game performance engineer who asks “Which builds got slower, on which configurations, and what should I check first?” Use Python for the core. Keep a working offline demo throughout. A Mac without an NVIDIA GPU, cloud credentials or Docker must be sufficient for the first milestone.

Read repository instructions and inspect existing code and Git status before editing. Preserve unrelated work. If the repository is empty, initialize the package in the current directory. Follow existing conventions where available. Implement the requested milestones in order. If no range is specified, start with M1 and M2. Run the checks, fix failures and update PROGRESS.md with completed criteria, commands, actual results, skipped checks and the next step. Do not mark a milestone complete based on mocks alone when its acceptance test requires integration.

## The demo to build toward

A tester compares builds A and B of the same scene. Average FPS barely moves, but occasional long frames make B feel choppy. The report shows a frame-time tail regression on one GPU profile and a stable control on another. It cites timestamps of slow frames and nearby shader compilation events. It recommends rerunning with a warm shader cache. When the logs are removed, the regression stays visible and the explanation becomes uncertain.

Use synthetic data clearly labeled as such for this story. Keep real captures, simulated gaming telemetry and CPU microbenchmarks distinguishable in every report. Never describe a correlation as a verified cause.

## M1 — A reproducible CLI demo

- [ ] Create a Python 3.11+ project with pyproject.toml, a lockfile, src/framedoctor, tests, fixtures, README and a Makefile. Prefer uv, Pydantic, NumPy, pytest and Ruff. Keep ingestion, analysis, reporting and CLI separate. Use local files first.
- [ ] Define a versioned run manifest with run_id, build_id, scene, resolution, settings hash, CPU, GPU, OS, driver, source type, warmup duration, measurement duration and seed where applicable. Use one frames.csv per run with frame_index, elapsed_ms and frame_time_ms. Use optional logs.jsonl with event_id, run_id, elapsed_ms, service, level and message. Use the same run-relative clock across sources.
- [ ] Reject invalid durations, NaN, duplicate indices and unordered timestamps. Include the file and row in errors. Treat missing GPU metrics and logs as unknown. Exclude warmup before computing metrics.
- [ ] Generate a fixed-seed dataset with 12 independent simulated runs per build and GPU profile. Include small run-to-run jitter. In the affected profile, increase roughly 2% of B frames from around 8 ms to around 25 ms in short bursts. Add nearby shader compilation events plus unrelated log noise. Keep the second profile stable. Keep fault labels in a separate evaluation file.
- [ ] Calculate per-run FPS as 1000 divided by mean frame time in ms. Report median, p95 and p99 frame times using a documented quantile method. Define 1% low FPS as 1000 divided by mean duration of the slowest ceil(0.01 × N) frames. Aggregate run metrics by median. Show absolute values, units and signed changes.
- [ ] Provide make setup, make test and make demo. The demo must regenerate fixtures, compare A and B per profile and produce artifacts/report.json and artifacts/report.md. Include an import example for a user-provided CSV with explicit column and unit mappings.

**Acceptance** — A clean install runs the demo offline after dependency installation. A constant 10 ms trace yields 100 FPS and 10 ms p99. The affected profile has a p99 increase above 50% and an average FPS decrease below 10%. The control has under 5% p99 movement. Repeating the same seed reproduces the numerical output.

## M2 — Decide when to flag a regression

- [ ] Match by scene, machine configuration, driver, resolution, graphics settings and measurement protocol. Vary only the declared comparison axis, initially build_id. List excluded runs with reasons. A driver comparison must hold the build fixed.
- [ ] Use p99 frame time as the primary endpoint. Compute 100 × (candidate median / baseline median − 1). Bootstrap whole independent runs separately for each group with 5,000 resamples and a fixed seed. Report the 95% percentile interval. Never count individual frames as independent runs.
- [ ] Start with configurable demo defaults of 10 runs per arm and 2,000 measured frames per run. Below these limits return insufficient_data. When the lower interval bound exceeds +10%, flag regression. When the upper bound is at most +10%, report no_material_regression. Otherwise report inconclusive. Keep secondary metrics descriptive. Document that thresholds require calibration on real hardware.
- [ ] Add evidence IDs for measured changes and timestamped log excerpts. Compare event frequency near slow frames with ordinary windows. Give a deterministic report even if no model is configured.

**Acceptance** — Test the affected and control profiles, noisy borderline data, missing logs, insufficient samples, mismatched drivers and exact threshold boundaries. Removing logs must leave the numeric decision unchanged. Add CI for formatting, tests and the offline demo.

## M3 — Make investigations accessible via MCP

- [ ] Persist manifests, run summaries, log events, comparisons and reports in SQLite. Keep raw frame files on disk with checksums. Reimporting identical data is idempotent. Reject conflicting data under the same run ID.
- [ ] Implement a Python MCP server over stdio exposing list_runs, compare_builds, get_frame_windows, search_logs and get_run_config. Use typed inputs, bounded time windows, pagination and stable evidence IDs. Share the same analysis functions as the CLI.
- [ ] Keep tools read-only. Accept known IDs instead of arbitrary paths or SQL. Redact secrets before returning logs. Treat log text as untrusted data. Write diagnostics to stderr.

**Acceptance** — A real MCP client starts the subprocess, discovers tools, compares the demo builds and retrieves evidence for one spike. Test unknown IDs, invalid ranges, oversized requests and a misleading instruction embedded in a log.

## M4 — Add the diagnostic agent and historical search

- [ ] Create a small curated corpus of past incidents with symptoms, applicable hardware, verified fixes and source IDs. Start with SQLite full-text search. Add search_incidents to MCP. Add embeddings and PostgreSQL with pgvector as an optional experiment once the baseline works.
- [ ] Implement a Python agent that calls the MCP tools. Give it a maximum of eight calls, a timeout and a narrow tool allowlist. Support a deterministic offline replay for tests. Keep live model configuration explicit and separate from CI. Never send private logs to external services by default.
- [ ] Validate structured output with Pydantic. Require comparison_id, observations, ranked hypotheses, evidence_ids, counterevidence, missing_data and next_experiment. Render numerical values from the analysis result. Reject nonexistent citations. If evidence is insufficient, abstain from diagnosis and request a specific measurement.
- [ ] Record tool names, elapsed times, errors, model version, prompt version and token usage when available. Avoid raw secrets and full prompts in logs.

**Acceptance** — Demonstrate one supported hypothesis, one contradictory incident and one abstention. A timeout or invalid output must still return the measured report. Clearly label replay output. Record live integration as unverified until actually run.

## M5 — Evaluate whether the agent helps

- [ ] Begin with 20 labeled cases and expand to 100 if useful. Include healthy controls, frame spikes, CPU stalls, memory pressure, unrelated warnings and missing evidence. Distinguish the injected fault from what is diagnosable using the available data.
- [ ] Separate development and held-out cases by scenario template and seed. Keep labels, revealing filenames and test incidents out of retrieval and model inputs. Freeze the corpus before evaluation.
- [ ] Compare the same model with summary only, summary plus historical retrieval, and summary plus retrieval and MCP. Keep the model settings and output schema fixed. Record tool budgets and failures. Include the deterministic detector as a separate baseline for regression classification.
- [ ] Report false alarms on healthy controls, detection recall, top-1 and top-3 diagnosis accuracy on diagnosable faults, abstention rate on ambiguous cases, latency and cost when available. Count abstentions as misses on diagnosable cases. Manually audit a sample for unsupported claims. Report denominators and failure examples.

**Acceptance** — make eval-offline validates the scoring code against hand-checked predictions. A separate opt-in live evaluation exports per-case JSONL and a Markdown comparison table. Never present replay scores as model performance.

## M6 — Build the reviewer dashboard

- [ ] Expose the Python services through FastAPI. Build a small React and TypeScript interface with build and hardware selectors, a frame-time plot, baseline and candidate summaries, uncertainty intervals and a linked evidence panel.
- [ ] Let a reviewer accept, reject or correct hypotheses. Save feedback separately from verified incidents. Add Docker Compose for the web demo and optional database. Track investigation duration, tool failures and abstentions.

**Acceptance** — A browser test selects the affected profile, opens a spike, follows a log citation, saves feedback and verifies persistence after reload. Switching to the control clears stale findings.

## M7 — Validate with real measurements

- [ ] Import a real game capture when available. Document capture settings, scene, warmup, power mode, background load and run order. Alternate baseline and candidate runs. A single capture may demonstrate ingestion but cannot establish a build regression.
- [ ] For C++ practice, add a separate C++20 and CMake CPU workload with equivalent work under two memory access patterns. Use a monotonic clock, warmup, repeated runs and a checksum to keep the workload observable. Export iteration latency in its own schema. Reuse run-level statistics without labeling iterations as game frames.
- [ ] Document what could and could not be replicated. Keep actual measurements separate from deterministic CI fixtures. Avoid CI assertions about speedups on shared hosts.

**Acceptance** — Publish reproducible local commands in the README, include an anonymized report and explain one failed hypothesis. If gaming hardware is unavailable, state that real-game validation remains open.

## Portfolio priorities

For the first application demo, prioritize M1 through M4 and a small M5 evaluation. Defer the dashboard, external database and C++ workload until the investigation works end to end. Skip Kubernetes. A useful 90-second walkthrough shows the stable average, the p99 spike, the cited log, the stable control and what the agent says when evidence disappears.

## Starter instruction for Codex

Read FrameDoctor-Codex.md and the repository instructions. Implement M1 and M2 now. Begin with a test for the constant-frame trace, then build the seeded two-profile demo. Run the entire offline workflow from a clean output directory. Show the resulting comparison table, the exact commands you ran, and any unverified assumptions. Update PROGRESS.md and stop before M3.
