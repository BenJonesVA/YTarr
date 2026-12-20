"""video.backlog: found in the back catalogue rather than as a new upload

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("video") as batch_op:
        batch_op.add_column(
            sa.Column("backlog", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    # Existing rows: everything a channel's first listing created (one transaction, so within
    # moments of its earliest row) and anything skipped as older than the backfill window.
    op.execute(
        """
        UPDATE video SET backlog = 1
        WHERE skip_reason = 'before subscription'
           OR discovered_at <= (
                SELECT datetime(min(v2.discovered_at), '+5 minutes')
                FROM video AS v2 WHERE v2.channel_id = video.channel_id
           )
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("video") as batch_op:
        batch_op.drop_column("backlog")
