"""S0: ops schema with pipeline run log and dataset registry.

Revision ID: s00_ops
Revises:
Create Date: 2026-10-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "s00_ops"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("create schema if not exists ops")

    op.create_table(
        "pipeline_runs",
        sa.Column("run_id", pg.UUID(as_uuid=False), primary_key=True),
        sa.Column("stage", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("git_sha", sa.Text),
        sa.Column("config_hash", sa.Text),
        sa.Column("summary", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint("status in ('running', 'succeeded', 'failed')", name="ck_pipeline_runs_status"),
        schema="ops",
    )
    op.create_index("ix_pipeline_runs_stage", "pipeline_runs", ["stage", "started_at"], schema="ops")

    op.create_table(
        "dataset_registry",
        sa.Column("dataset_key", sa.Text, nullable=False),
        sa.Column("file_path", sa.Text, nullable=False),
        sa.Column("source_url", sa.Text),
        sa.Column("licence", sa.Text),
        sa.Column("publisher", sa.Text),
        sa.Column("published_on", sa.Date),
        sa.Column("sha256", sa.Text),
        sa.Column("n_rows", sa.BigInteger),
        sa.Column("downloaded_at", sa.DateTime(timezone=True)),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("notes", sa.Text),
        sa.Column("run_id", pg.UUID(as_uuid=False), sa.ForeignKey("ops.pipeline_runs.run_id")),
        sa.Column("registered_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("dataset_key", "file_path", name="pk_dataset_registry"),
        sa.CheckConstraint("mode in ('real', 'fallback', 'api')", name="ck_dataset_registry_mode"),
        schema="ops",
    )


def downgrade() -> None:
    op.drop_table("dataset_registry", schema="ops")
    op.drop_table("pipeline_runs", schema="ops")
    op.execute("drop schema if exists ops")
