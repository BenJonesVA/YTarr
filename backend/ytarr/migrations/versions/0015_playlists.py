"""follow playlists as sources of their own

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-20 13:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel") as b:
        b.add_column(
            sa.Column(
                "kind",
                sa.Enum("CHANNEL", "PLAYLIST", name="sourcekind"),
                nullable=False,
                server_default="CHANNEL",
            )
        )
        b.add_column(sa.Column("owner_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True))


def downgrade() -> None:
    # Playlists can't be represented any more: drop them and the videos filed under them.
    op.execute(
        "DELETE FROM video WHERE channel_id IN (SELECT id FROM channel WHERE kind = 'PLAYLIST')"
    )
    op.execute("DELETE FROM channel WHERE kind = 'PLAYLIST'")
    with op.batch_alter_table("channel") as b:
        b.drop_column("owner_name")
        b.drop_column("kind")
