"""requests for single videos

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-20 12:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString
DT = ytarr.db.models.UTCDateTime


def _table(*extra: sa.Column) -> sa.Table:
    """channelrequest as it stands, without its unique key (batch mode then adds the new one)."""
    return sa.Table(
        "channelrequest",
        sa.MetaData(),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("channel_id", S(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("handle", S(), nullable=True),
        sa.Column("avatar_url", S(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("PENDING", "APPROVED", "DECLINED", "ADDED", name="requeststatus"),
            nullable=False,
        ),
        sa.Column("note", S(), nullable=True),
        sa.Column("created_at", DT(), nullable=False),
        sa.Column("decided_at", DT(), nullable=True),
        sa.Column("decided_by", S(), nullable=True),
        *extra,
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_channelrequest_user_id", "user_id"),
        sa.Index("ix_channelrequest_status", "status"),
    )


def upgrade() -> None:
    # One request per user and channel becomes one per user, channel and video ("" = channel).
    with op.batch_alter_table("channelrequest", copy_from=_table(), recreate="always") as b:
        b.add_column(sa.Column("video_id", S(), nullable=False, server_default=""))
        b.add_column(sa.Column("video_title", S(), nullable=True))
        b.create_unique_constraint(
            "uq_channelrequest_user_video", ["user_id", "channel_id", "video_id"]
        )


def downgrade() -> None:
    op.execute("DELETE FROM channelrequest WHERE video_id != ''")
    cols = (
        sa.Column("video_id", S(), nullable=False, server_default=""),
        sa.Column("video_title", S(), nullable=True),
    )
    with op.batch_alter_table("channelrequest", copy_from=_table(*cols), recreate="always") as b:
        b.drop_column("video_title")
        b.drop_column("video_id")
        b.create_unique_constraint("uq_channelrequest_user_channel", ["user_id", "channel_id"])
