"""custom roles: named permission sets for regular users

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20 20:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import ytarr.db.models

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customrole",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False, unique=True),
        sa.Column("permissions", sa.JSON(), nullable=False),
        sa.Column("created_at", ytarr.db.models.UTCDateTime(), nullable=False),
    )
    with op.batch_alter_table("user") as b:
        b.add_column(sa.Column("role_id", sa.Integer(), nullable=True))
        b.create_foreign_key(
            "fk_user_role_id_customrole", "customrole", ["role_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("user") as b:
        b.drop_constraint("fk_user_role_id_customrole", type_="foreignkey")
        b.drop_column("role_id")
    op.drop_table("customrole")
