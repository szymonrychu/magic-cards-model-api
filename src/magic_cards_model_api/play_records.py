"""The typed rows of matches, own decks, game results, game events and seat runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .agent_settings import AgentSettings

MATCH_FIELDS = (
    "seats",
    "options",
    "status",
    "winner",
    "held_pool",
    "seen_at",
    "finished_at",
)
SIDEBOARDING_FIELDS = ("decklist", "on_the_play")
SEAT_RUN_FIELDS = (
    "stops",
    "one_time_stops",
    "yields",
    "auto_answers",
    "keep_priority",
    "order_identical_triggers",
    "run",
)


def check_fields(changes: dict[str, Any], allowed: tuple[str, ...]) -> None:
    unknown = set(changes) - set(allowed)
    if unknown:
        raise TypeError(f"unknown fields: {', '.join(sorted(unknown))}")


@dataclass(frozen=True)
class SeatDeck:
    deck_id: str | None = None
    deck_name: str | None = None
    deck_fingerprint: str | None = None


@dataclass(frozen=True)
class MatchSeat:
    player: str
    decklist: str
    deck: SeatDeck = SeatDeck()
    ai: AgentSettings | None = None


@dataclass(frozen=True)
class Match:
    id: str
    owner_user_id: str | None
    best_of: int
    seats: list[MatchSeat]
    status: str
    created_at: datetime
    updated_at: datetime
    options: dict[str, Any] = field(default_factory=dict)
    winner: str | None = None
    held_pool: str | None = None
    seen_at: datetime | None = None
    """The last sign of life of the player the place is held for."""
    finished_at: datetime | None = None


@dataclass(frozen=True)
class MatchSideboarding:
    """What one seat brings into game `game_number` of a match."""

    match_id: str
    game_number: int
    player: str
    updated_at: datetime
    decklist: str | None = None
    on_the_play: bool | None = None
    """The chooser's answer; `None` for the seat that does not choose."""


@dataclass(frozen=True)
class UserDeck:
    id: str
    sub: str
    name: str
    text: str
    fingerprint: str
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class GameResult:
    """One finished or abandoned game, from the side of `player`."""

    game_id: str
    player: str
    opponent: str
    finished_at: datetime
    winner: str | None = None
    drawn: bool = False
    abandoned: bool = False
    owner_user_id: str | None = None
    match_id: str | None = None
    game_number: int | None = None
    deck: SeatDeck = SeatDeck()
    opponent_deck: SeatDeck = SeatDeck()
    ai_model: str | None = None
    ai_effort: str | None = None
    on_the_play: str | None = None
    """Who took the first turn; `None` where that must not count."""
    turns: int | None = None
    started_at: datetime | None = None


@dataclass(frozen=True)
class ResultFacts:
    """What a game's result row is made from, read without building its board."""

    owner_user_id: str | None
    lobby: bool
    players: list[str]
    """In seat order."""
    ai_players: frozenset[str]
    decklists: dict[str, str]
    seat_decks: dict[str, SeatDeck]
    agent_settings: dict[str, AgentSettings]
    created_at: datetime | None
    archived_at: datetime | None
    winner: str | None
    drawn: bool
    turns: int
    ended_at: datetime | None
    """When the `game_over` row was written."""
    first_player: str | None
    """Named by the `create_game` row when the start was random or chosen."""
    login_player: str | None
    """The starter's seat, by the `create_game` row; older games have none."""
    last_row_at: datetime | None
    match_id: str | None = None
    game_number: int | None = None
    buddies: list[str] | None = None
    """Who had a buddy, by the `create_game` row; older games do not say."""


@dataclass(frozen=True)
class GameEvent:
    number: int
    payload: dict[str, Any]
    created_at: datetime
    ledger_seq: int | None = None


@dataclass(frozen=True)
class SeatRun:
    """One seat's passing settings in one game, and the pass-until now running."""

    game_id: str
    player: str
    updated_at: datetime
    stops: dict[str, Any] = field(default_factory=dict)
    one_time_stops: list[Any] = field(default_factory=list)
    yields: list[Any] = field(default_factory=list)
    auto_answers: list[Any] = field(default_factory=list)
    keep_priority: bool = True
    order_identical_triggers: bool = False
    run: dict[str, Any] | None = None
