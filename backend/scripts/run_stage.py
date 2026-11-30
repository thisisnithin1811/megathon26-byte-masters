"""Run one pipeline stage: `uv run python scripts/run_stage.py s2` (what each Makefile target calls)."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time

from greenhome.logging import get_logger
from greenhome.stages import STAGES

log = get_logger("run_stage")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=sorted(STAGES))
    args = parser.parse_args(argv)

    module = importlib.import_module(STAGES[args.stage])
    started = time.perf_counter()
    summary = module.run()
    elapsed = time.perf_counter() - started
    print(f"\n=== Stage Summary: {args.stage.upper()} ({elapsed:,.0f}s) ===")
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
