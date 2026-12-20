"""channels added for single videos are not followed

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-20 22:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(sa.Column("followed", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.drop_column("followed")
