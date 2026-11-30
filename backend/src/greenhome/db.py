"""Neon Postgres access: engines, connection check, Alembic upgrades and bulk COPY loads."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import polars as pl
from sqlalchemy import Engine, create_engine, text

from greenhome.config import BACKEND_DIR, get_settings
from greenhome.logging import get_logger

log = get_logger(__name__)


def _sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ValueError("DATABASE_URL must start with postgresql://")


@lru_cache(maxsize=2)
def get_engine(direct: bool = False) -> Engine:
    """Pooled engine for normal work; direct (unpooled) engine for migrations and COPY."""
    settings = get_settings()
    url = settings.database_url_unpooled if direct else settings.database_url
    return create_engine(_sqlalchemy_url(url), pool_pre_ping=True, future=True)


def check_connection() -> dict[str, str]:
    """Return server version, database, role, endpoint and configured Neon branch."""
    settings = get_settings()
    with get_engine().connect() as conn:
        row = conn.execute(
            text("select version(), current_database(), current_user, current_setting('server_version')")
        ).one()
    host = urlsplit(settings.database_url).hostname or ""
    return {
        "server_version": row[3],
        "version_string": row[0],
        "database": row[1],
        "role": row[2],
        "endpoint": host.split(".")[0].removesuffix("-pooler"),
        "branch": settings.neon_branch,
    }


def migrate_to(revision: str) -> None:
    """Apply Alembic migrations up to `revision` (each stage applies only its own)."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(cfg, revision)
    log.info("migrated", revision=revision)


def table_exists(schema: str, table: str) -> bool:
    with get_engine().connect() as conn:
        return bool(
            conn.execute(
                text("select to_regclass(:name) is not null"), {"name": f"{schema}.{table}"}
            ).scalar()
        )


def _copy_value(value: Any) -> str:
    """Render one value for Postgres COPY text format."""
    if value is None:
        return r"\N"
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return r"\N"
    if isinstance(value, bool):
        return "t" if value else "f"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict | list):
        value = json.dumps(value, ensure_ascii=False, default=str)
    s = str(value)
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def copy_rows(
    table: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    batch_size: int = 50_000,
) -> int:
    """Bulk-load rows into `schema.table` with COPY, in batches. Returns rows written."""
    engine = get_engine(direct=True)
    col_sql = ", ".join(f'"{c}"' for c in columns)
    total = 0
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        buffer: list[str] = []

        def flush() -> None:
            nonlocal buffer
            if not buffer:
                return
            payload = "\n".join(buffer) + "\n"
            with cur.copy(f"COPY {table} ({col_sql}) FROM STDIN") as cp:  # type: ignore[attr-defined]
                cp.write(payload)
            buffer = []

        for row in rows:
            buffer.append("\t".join(_copy_value(v) for v in row))
            total += 1
            if len(buffer) >= batch_size:
                flush()
        flush()
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()
    return total


def copy_frame(table: str, df: pl.DataFrame, batch_size: int = 50_000) -> int:
    """COPY a polars DataFrame into `table`; column names must match the table."""
    if df.height == 0:
        return 0
    return copy_rows(table, df.columns, df.iter_rows(), batch_size=batch_size)


def replace_table(table: str, df: pl.DataFrame, batch_size: int = 50_000) -> int:
    """Stage-owned reload: delete every row, then COPY the new rows (idempotent re-runs)."""
    with get_engine(direct=True).begin() as conn:
        conn.execute(text(f"delete from {table}"))
    n = copy_frame(table, df, batch_size=batch_size)
    log.info("table_reloaded", table=table, rows=n)
    return n


def fetch_frame(sql: str, params: dict[str, Any] | None = None) -> pl.DataFrame:
    with get_engine().connect() as conn:
        result = conn.execute(text(sql), params or {})
        rows = result.fetchall()
        return pl.DataFrame([tuple(r) for r in rows], schema=list(result.keys()), orient="row")


def csv_buffer(df: pl.DataFrame) -> io.StringIO:
    buf = io.StringIO()
    df.write_csv(buf)
    buf.seek(0)
    return buf
