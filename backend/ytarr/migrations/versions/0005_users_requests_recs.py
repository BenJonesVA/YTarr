"""users (Plex sign-in), channel requests, recommendations

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20 23:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

import ytarr.db.models

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

S = sqlmodel.sql.sqltypes.AutoString
DT = ytarr.db.models.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", S(), nullable=False),
        sa.Column("role", sa.Enum("ADMIN", "USER", name="role"), nullable=False),
        sa.Column("password_hash", S(), nullable=True),
        sa.Column("plex_id", sa.Integer(), nullable=True),
        sa.Column("plex_username", S(), nullable=True),
        sa.Column("plex_thumb", S(), nullable=True),
        sa.Column("plex_owner", sa.Boolean(), nullable=False),
        sa.Column("plex_watch", sa.JSON(), nullable=False),
        sa.Column("auto_approve", sa.Boolean(), nullable=False),
        sa.Column("yt_handle", S(), nullable=True),
        sa.Column("yt_channel_id", S(), nullable=True),
        sa.Column("yt_cookies_enc", S(), nullable=True),
        sa.Column("yt_feed_ok_at", DT(), nullable=True),
        sa.Column("yt_feed_error", S(), nullable=True),
        sa.Column("recs_refreshed_at", DT(), nullable=True),
        sa.Column("created_at", DT(), nullable=False),
        sa.Column("last_login_at", DT(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plex_id"),
    )
    with op.batch_alter_table("user") as b:
        b.create_index(b.f("ix_user_username"), ["username"], unique=False)

    # The single admin account becomes the first user.
    op.execute(
        "INSERT INTO user (id, username, role, password_hash, plex_owner, plex_watch, "
        "auto_approve, created_at) "
        "SELECT id, username, 'ADMIN', password_hash, 0, '{}', 1, created_at FROM adminuser"
    )
    op.drop_table("adminuser")

    op.create_table(
        "channelrequest",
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
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "channel_id"),
    )
    with op.batch_alter_table("channelrequest") as b:
        b.create_index(b.f("ix_channelrequest_user_id"), ["user_id"], unique=False)
        b.create_index(b.f("ix_channelrequest_status"), ["status"], unique=False)

    op.create_table(
        "recommendation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("channel_id", S(), nullable=False),
        sa.Column("name", S(), nullable=False),
        sa.Column("handle", S(), nullable=True),
        sa.Column("thumb_url", S(), nullable=True),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("videos", sa.JSON(), nullable=False),
        sa.Column("refreshed_at", DT(), nullable=False),
        sa.Column("dismissed", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "channel_id"),
    )
    with op.batch_alter_table("recommendation") as b:
        b.create_index(b.f("ix_recommendation_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_table("recommendation")
    op.drop_table("channelrequest")
    op.create_table(
        "adminuser",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", S(), nullable=False),
        sa.Column("password_hash", S(), nullable=False),
        sa.Column("created_at", DT(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "INSERT INTO adminuser (id, username, password_hash, created_at) "
        "SELECT id, username, password_hash, created_at FROM user "
        "WHERE role = 'ADMIN' AND password_hash IS NOT NULL ORDER BY id LIMIT 1"
    )
    op.drop_table("user")
