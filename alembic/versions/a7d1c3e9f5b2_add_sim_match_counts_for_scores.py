"""add sim_claude_matches.counts_for_scores

Revision ID: a7d1c3e9f5b2
Revises: 9b3e5d7a1c24
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7d1c3e9f5b2"
down_revision: str | Sequence[str] | None = "9b3e5d7a1c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sim_claude_matches",
        sa.Column("counts_for_scores", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("sim_claude_matches", "counts_for_scores")
