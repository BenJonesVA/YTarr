"""signed-in browsers, so signing out really ends a session

Everyone has to sign in once more after this: older cookies name no session.

Revision ID: 0019
Revises: 0018
Create Date: 2027-01-01 16:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

from ytarr.db.models import UTCDateTime

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loginsession",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_loginsession_user_id", "loginsession", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_loginsession_user_id", table_name="loginsession")
    op.drop_table("loginsession")
