"""add matches, user decks, game results, game events, seat runs

Revision ID: e2b6f0a4c9d1
Revises: b7d1e4a2c9f5
Create Date: 2026-12-29 18:00:00.000000

Only adds, so the previous version keeps working against the new schema.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2b6f0a4c9d1"
down_revision: str | Sequence[str] | None = "b7d1e4a2c9f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _text(name: str, nullable: bool = False, **kwargs: bool) -> sa.Column:
    return sa.Column(name, sa.String(), nullable=nullable, **kwargs)


def _time(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.add_column("games", _text("match_id", nullable=True))
    op.add_column("games", sa.Column("game_number", sa.Integer(), nullable=True))
    op.add_column("games", sa.Column("seat_decks", JSONB(), nullable=True))
    op.create_index(
        "uq_games_match_id_game_number", "games", ["match_id", "game_number"], unique=True
    )

    op.create_table(
        "matches",
        _text("id", primary_key=True),
        _text("owner_user_id", nullable=True),
        sa.Column("best_of", sa.Integer(), nullable=False),
        sa.Column("seats", JSONB(), nullable=False),
        sa.Column("options", JSONB(), nullable=False),
        _text("status"),
        _text("winner", nullable=True),
        _text("held_pool", nullable=True),
        _time("seen_at", nullable=True),
        _time("created_at"),
        _time("updated_at"),
        _time("finished_at", nullable=True),
    )
    op.create_index(
        "ix_matches_owner_user_id_created_at", "matches", ["owner_user_id", "created_at"]
    )

    op.create_table(
        "match_sideboardings",
        _text("match_id", primary_key=True),
        sa.Column("game_number", sa.Integer(), primary_key=True, autoincrement=False),
        _text("player", primary_key=True),
        sa.Column("decklist", sa.Text(), nullable=True),
        sa.Column("on_the_play", sa.Boolean(), nullable=True),
        _time("updated_at"),
    )

    op.create_table(
        "user_decks",
        _text("id", primary_key=True),
        _text("sub"),
        _text("name"),
        sa.Column("text", sa.Text(), nullable=False),
        _text("fingerprint"),
        _time("created_at"),
        _time("updated_at"),
        _time("deleted_at", nullable=True),
    )
    op.create_index("ix_user_decks_sub", "user_decks", ["sub"])

    op.create_table(
        "game_results",
        _text("game_id", primary_key=True),
        _text("player"),
        _text("opponent"),
        _time("finished_at"),
        _text("winner", nullable=True),
        sa.Column("drawn", sa.Boolean(), nullable=False),
        sa.Column("abandoned", sa.Boolean(), nullable=False),
        _text("owner_user_id", nullable=True),
        _text("match_id", nullable=True),
        sa.Column("game_number", sa.Integer(), nullable=True),
        _text("deck_id", nullable=True),
        _text("deck_name", nullable=True),
        _text("deck_fingerprint", nullable=True),
        _text("opponent_deck_id", nullable=True),
        _text("opponent_deck_name", nullable=True),
        _text("opponent_deck_fingerprint", nullable=True),
        _text("ai_model", nullable=True),
        _text("ai_effort", nullable=True),
        _text("on_the_play", nullable=True),
        sa.Column("turns", sa.Integer(), nullable=True),
        _time("started_at", nullable=True),
    )
    op.create_index(
        "ix_game_results_owner_user_id_finished_at",
        "game_results",
        ["owner_user_id", "finished_at"],
    )
    op.create_index("ix_game_results_match_id", "game_results", ["match_id"])

    op.create_table(
        "game_events",
        _text("game_id"),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("ledger_seq", sa.Integer(), nullable=True),
        sa.Column("payload", JSONB(), nullable=False),
        _time("created_at"),
        sa.PrimaryKeyConstraint("game_id", "number", name="pk_game_events"),
    )

    op.create_table(
        "seat_runs",
        _text("game_id", primary_key=True),
        _text("player", primary_key=True),
        sa.Column("stops", JSONB(), nullable=False),
        sa.Column("one_time_stops", JSONB(), nullable=False),
        sa.Column("yields", JSONB(), nullable=False),
        sa.Column("auto_answers", JSONB(), nullable=False),
        sa.Column("keep_priority", sa.Boolean(), nullable=False),
        sa.Column("order_identical_triggers", sa.Boolean(), nullable=False),
        sa.Column("run", JSONB(), nullable=True),
        _time("updated_at"),
    )


def downgrade() -> None:
    for table in (
        "seat_runs",
        "game_events",
        "game_results",
        "user_decks",
        "match_sideboardings",
        "matches",
    ):
        op.drop_table(table)
    op.drop_index("uq_games_match_id_game_number", table_name="games")
    for column in ("seat_decks", "game_number", "match_id"):
        op.drop_column("games", column)
