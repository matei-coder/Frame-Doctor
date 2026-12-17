UV ?= $(or $(wildcard .bootstrap/bin/uv),uv)
DEMO_DIR ?= fixtures/demo
ARTIFACT_DIR ?= artifacts
DEMO_SEED ?= 42

.PHONY: setup test demo

setup:
	$(UV) sync --locked

test:
	$(UV) run --offline --no-sync pytest

demo:
	$(UV) run --offline --no-sync framedoctor generate "$(DEMO_DIR)" --seed "$(DEMO_SEED)"
	$(UV) run --offline --no-sync framedoctor compare "$(DEMO_DIR)" --baseline A --candidate B --output "$(ARTIFACT_DIR)"
