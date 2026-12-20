"""invite-only sign-in

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20 20:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString
DT = ytarr.db.models.UTCDateTime


def upgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.add_column(sa.Column("plex_email", S(), nullable=True))
        b.add_column(sa.Column("invited_at", DT(), nullable=True))
        b.add_column(sa.Column("invited_by", S(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.drop_column("invited_by")
        b.drop_column("invited_at")
        b.drop_column("plex_email")
