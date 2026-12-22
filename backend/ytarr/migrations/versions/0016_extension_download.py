"""a downloaded copy of the browser extension connects when it is first used

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-22 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.add_column(sa.Column("ext_next_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        b.create_unique_constraint("uq_user_ext_next_hash", ["ext_next_hash"])


def downgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.drop_constraint("uq_user_ext_next_hash", type_="unique")
        b.drop_column("ext_next_hash")
