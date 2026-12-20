"""browser extension pairing

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20 19:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString
DT = ytarr.db.models.UTCDateTime


def upgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.add_column(sa.Column("ext_token_hash", S(), nullable=True))
        b.add_column(sa.Column("ext_browser", S(), nullable=True))
        b.add_column(sa.Column("ext_paired_at", DT(), nullable=True))
        b.add_column(sa.Column("ext_synced_at", DT(), nullable=True))
        b.create_unique_constraint("uq_user_ext_token_hash", ["ext_token_hash"])


def downgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.drop_constraint("uq_user_ext_token_hash", type_="unique")
        b.drop_column("ext_synced_at")
        b.drop_column("ext_paired_at")
        b.drop_column("ext_browser")
        b.drop_column("ext_token_hash")
