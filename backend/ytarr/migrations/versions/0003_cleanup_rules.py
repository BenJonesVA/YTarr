"""cleanup rules: rulegroup, cleanupevent, video.leaving_rule_id

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-20 18:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rulegroup",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("channel_ids", sa.JSON(), nullable=False),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("grace_days", sa.Integer(), nullable=False),
        sa.Column("created_at", ytarr.db.models.UTCDateTime(), nullable=False),
        sa.Column("updated_at", ytarr.db.models.UTCDateTime(), nullable=False),
        sa.Column("last_run_at", ytarr.db.models.UTCDateTime(), nullable=True),
        sa.Column("last_matched", sa.Integer(), nullable=False),
        sa.Column("last_matched_bytes", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "cleanupevent",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ts", ytarr.db.models.UTCDateTime(), nullable=False),
        sa.Column("video_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("channel_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("channel_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("rule_id", sa.Integer(), nullable=True),
        sa.Column("rule_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("bytes_freed", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("cleanupevent") as batch_op:
        batch_op.create_index(batch_op.f("ix_cleanupevent_ts"), ["ts"], unique=False)
    with op.batch_alter_table("video") as batch_op:
        batch_op.add_column(sa.Column("leaving_rule_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("video") as batch_op:
        batch_op.drop_column("leaving_rule_id")
    op.drop_table("cleanupevent")
    op.drop_table("rulegroup")
