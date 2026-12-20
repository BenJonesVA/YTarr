"""resume point for videos watched part way

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20 23:30:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("video") as b:
        b.add_column(sa.Column("view_offset", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("video") as b:
        b.drop_column("view_offset")
