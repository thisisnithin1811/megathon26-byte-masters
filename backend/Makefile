# One target per stage. Every target runs through uv so the locked environment is used.
# Windows without GNU make: run the same thing with `uv run python scripts/run_stage.py s0`.
UV ?= uv
RUN = $(UV) run python scripts/run_stage.py

.PHONY: s0 s1 s2 s3 s4 s5 s6 s7 s8 all test test-fast lint typecheck

s0:
	$(RUN) s0

s1:
	$(RUN) s1

s2:
	$(RUN) s2

s3:
	$(RUN) s3

s4:
	$(RUN) s4

s5:
	$(RUN) s5

s6:
	$(RUN) s6

s7:
	$(RUN) s7

s8:
	$(RUN) s8

all: s0 s1 s2 s3 s4 s5 s6 s7 s8

test:
	$(UV) run pytest

test-fast:
	$(UV) run pytest -m "not db and not data"

lint:
	$(UV) run ruff check src tests scripts

typecheck:
	$(UV) run mypy src
