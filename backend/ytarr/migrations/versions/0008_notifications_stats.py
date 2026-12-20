"""notifications and stats

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20 22:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString
DT = ytarr.db.models.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "notifier",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("url_enc", S(), nullable=False),
        sa.Column("events", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", DT(), nullable=False),
        sa.Column("last_sent_at", DT(), nullable=True),
        sa.Column("last_error", S(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "statsnapshot",
        sa.Column("day", S(), nullable=False),
        sa.Column("channels", sa.Integer(), nullable=False),
        sa.Column("videos", sa.Integer(), nullable=False),
        sa.Column("bytes", sa.Integer(), nullable=False),
        sa.Column("watched", sa.Integer(), nullable=False),
        sa.Column("free_bytes", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("day"),
    )


def downgrade() -> None:
    op.drop_table("statsnapshot")
    op.drop_table("notifier")
