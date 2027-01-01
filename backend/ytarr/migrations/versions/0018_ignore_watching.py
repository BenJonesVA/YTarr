"""channels and playlists whose watch progress is ignored

Revision ID: 0018
Revises: 0017
Create Date: 2027-01-01 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(
            sa.Column("ignore_watching", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.drop_column("ignore_watching")
