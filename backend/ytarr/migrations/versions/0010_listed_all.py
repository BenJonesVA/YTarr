"""when a channel's whole back catalogue was last listed

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20 18:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import ytarr.db.models

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(sa.Column("listed_all_at", ytarr.db.models.UTCDateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.drop_column("listed_all_at")
