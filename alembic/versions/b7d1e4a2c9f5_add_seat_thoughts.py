"""add seat_thoughts

Revision ID: b7d1e4a2c9f5
Revises: a7d1c3e9f5b2
Create Date: 2026-12-29 12:00:00.000000

What an AI seat thought, read off its Session before the Session is stopped.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d1e4a2c9f5"
down_revision: str | Sequence[str] | None = "a7d1c3e9f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "seat_thoughts",
        sa.Column("game_id", sa.String(), primary_key=True),
        sa.Column("player", sa.String(), primary_key=True),
        sa.Column("session_uid", sa.String(), primary_key=True),
        sa.Column("thoughts", JSONB(), nullable=False),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("seat_thoughts")
