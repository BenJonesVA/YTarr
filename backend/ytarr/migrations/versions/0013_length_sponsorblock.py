"""per-channel length limits and SponsorBlock mode

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-20 23:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(sa.Column("min_minutes", sa.Integer(), nullable=True))
        b.add_column(sa.Column("max_minutes", sa.Integer(), nullable=True))
        b.add_column(sa.Column("sponsorblock", sqlmodel.sql.sqltypes.AutoString(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.drop_column("sponsorblock")
        b.drop_column("max_minutes")
        b.drop_column("min_minutes")
