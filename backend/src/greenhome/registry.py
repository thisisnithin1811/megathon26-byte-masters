"""ops.pipeline_runs and ops.dataset_registry: every stage run and every input file is recorded."""

from __future__ import annotations

import json
import subprocess
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text

from greenhome.config import BACKEND_DIR, config_hash
from greenhome.db import get_engine
from greenhome.logging import get_logger

log = get_logger(__name__)


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=BACKEND_DIR, capture_output=True, text=True, check=True
        )
        sha = out.stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "."], cwd=BACKEND_DIR, capture_output=True, text=True
        ).stdout.strip()
        return f"{sha}{'-dirty' if dirty else ''}"
    except (OSError, subprocess.CalledProcessError):
        return None


@dataclass
class RunContext:
    run_id: str
    stage: str
    summary: dict[str, Any] = field(default_factory=dict)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


@contextmanager
def pipeline_run(stage: str) -> Iterator[RunContext]:
    """Record a stage run: status running → succeeded/failed, with git sha, config hash and summary."""
    ctx = RunContext(run_id=str(uuid.uuid4()), stage=stage)
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into ops.pipeline_runs (run_id, stage, status, started_at, git_sha, config_hash, summary) "
                "values (:run_id, :stage, 'running', :started_at, :git_sha, :config_hash, '{}'::jsonb)"
            ),
            {
                "run_id": ctx.run_id,
                "stage": stage,
                "started_at": datetime.now(UTC),
                "git_sha": git_sha(),
                "config_hash": config_hash(),
            },
        )
    log.info("run_started", stage=stage, run_id=ctx.run_id)
    try:
        yield ctx
    except BaseException as exc:
        ctx.summary["error"] = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        _finish(ctx, "failed")
        raise
    _finish(ctx, "succeeded")


def _finish(ctx: RunContext, status: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "update ops.pipeline_runs set status = :status, finished_at = :finished_at, "
                "summary = cast(:summary as jsonb) where run_id = :run_id"
            ),
            {
                "status": status,
                "finished_at": datetime.now(UTC),
                "summary": json.dumps(ctx.summary, default=_json_default),
                "run_id": ctx.run_id,
            },
        )
    log.info("run_finished", stage=ctx.stage, run_id=ctx.run_id, status=status)


@dataclass
class DatasetRecord:
    dataset_key: str
    file_path: str
    source_url: str | None
    licence: str | None
    publisher: str | None
    published_on: date | None
    sha256: str | None
    n_rows: int | None
    downloaded_at: datetime | None
    mode: str  # real | fallback | api
    status: str  # registered | fallback | missing
    notes: str | None = None


def register_datasets(run_id: str, records: list[DatasetRecord]) -> None:
    """Upsert files into ops.dataset_registry keyed by (dataset_key, file_path)."""
    sql = text(
        """
        insert into ops.dataset_registry
            (dataset_key, file_path, source_url, licence, publisher, published_on, sha256, n_rows,
             downloaded_at, mode, status, notes, run_id, registered_at)
        values
            (:dataset_key, :file_path, :source_url, :licence, :publisher, :published_on, :sha256, :n_rows,
             :downloaded_at, :mode, :status, :notes, :run_id, now())
        on conflict (dataset_key, file_path) do update set
            source_url = excluded.source_url, licence = excluded.licence, publisher = excluded.publisher,
            published_on = excluded.published_on, sha256 = excluded.sha256, n_rows = excluded.n_rows,
            downloaded_at = excluded.downloaded_at, mode = excluded.mode, status = excluded.status,
            notes = excluded.notes, run_id = excluded.run_id, registered_at = now()
        """
    )
    with get_engine().begin() as conn:
        for r in records:
            conn.execute(sql, {**r.__dict__, "run_id": run_id})
    log.info("datasets_registered", n=len(records))
