"""add player_documents

Revision ID: c4e8a1f7d302
Revises: b7d1e4a2c9f5
Create Date: 2026-12-29 15:00:00.000000

Which game documents are to be uploaded, are uploaded, and are to be deleted again.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e8a1f7d302"
down_revision: str | Sequence[str] | None = "b7d1e4a2c9f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "player_documents",
        sa.Column("path", sa.String(), primary_key=True),
        sa.Column("game_id", sa.String(), nullable=False),
        sa.Column("player", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("stored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("player_documents")
