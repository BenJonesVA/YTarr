"""plex: video watch state

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20 21:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("video") as b:
        b.add_column(
            sa.Column("plex_rating_key", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        b.add_column(sa.Column("plex_views", sa.Integer(), nullable=True))
        b.add_column(sa.Column("plex_last_viewed_at", ytarr.db.models.UTCDateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("video") as b:
        b.drop_column("plex_last_viewed_at")
        b.drop_column("plex_views")
        b.drop_column("plex_rating_key")
