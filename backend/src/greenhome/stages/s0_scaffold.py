"""S0 – Scaffold: check the Neon connection, apply the S0 migration, record the run."""

from __future__ import annotations

from typing import Any

from greenhome.config import config_hash, ensure_dirs
from greenhome.db import check_connection, migrate_to, table_exists
from greenhome.logging import get_logger
from greenhome.registry import pipeline_run

log = get_logger(__name__)

S0_TABLES = [("ops", "pipeline_runs"), ("ops", "dataset_registry")]


def run() -> dict[str, Any]:
    ensure_dirs()
    info = check_connection()
    print(f"Neon connection OK: PostgreSQL {info['server_version']} | branch={info['branch']} "
          f"| endpoint={info['endpoint']} | database={info['database']} | role={info['role']}")
    migrate_to("s00_ops")
    missing = [f"{s}.{t}" for s, t in S0_TABLES if not table_exists(s, t)]
    if missing:
        raise RuntimeError(f"S0 tables missing after migration: {missing}")
    with pipeline_run("s0") as run_ctx:
        run_ctx.summary.update(
            {
                "server_version": info["server_version"],
                "branch": info["branch"],
                "endpoint": info["endpoint"],
                "tables": [f"{s}.{t}" for s, t in S0_TABLES],
                "config_hash": config_hash(),
            }
        )
    return {"run_id": run_ctx.run_id, **run_ctx.summary}
