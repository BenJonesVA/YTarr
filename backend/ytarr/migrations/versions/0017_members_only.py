"""members-only videos are skipped unless you're a member of the channel

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-23 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(sa.Column("member", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("video") as b:
        b.add_column(
            sa.Column("members_only", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    # Ones that already failed for this are now skips, except those someone asked for by hand.
    op.execute(
        """
        UPDATE video SET status = 'SKIPPED', skip_reason = 'members only', error = NULL, attempts = 0
        WHERE status = 'FAILED' AND priority = 0 AND error LIKE 'Members-only video%'
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("video") as b:
        b.drop_column("members_only")
    with op.batch_alter_table("channel") as b:
        b.drop_column("member")
