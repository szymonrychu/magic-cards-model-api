"""One result row per finished or abandoned lobby game, and the numbers made from them.

A game is finished once it has a winner or is a draw, and abandoned when it was
ended (End game, Forget, delete) before that. A game left lying is neither.
"""

from __future__ import annotations

import logging
import math
import threading
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from . import user_decks
from .play_records import GameResult, ResultFacts, SeatDeck
from .store import store
from .visibility import SIM_OWNER

logger = logging.getLogger(__name__)


def login_seat(facts: ResultFacts) -> str | None:
    """The seat of the login that owns the game, or `None` with no human in it."""
    return facts.login_player or next(
        (name for name in facts.players if name not in facts.ai_players), None
    )


def result_of(game_id: str, facts: ResultFacts) -> GameResult | None:
    """The row for this game, or `None`: still running, a simulator game, or no human in it."""
    if not facts.lobby or facts.owner_user_id == SIM_OWNER:
        return None
    finished = facts.ended_at is not None or facts.winner is not None or facts.drawn
    if not finished and facts.archived_at is None:
        return None
    player = login_seat(facts)
    opponent = next((name for name in facts.players if name != player), None)
    if player is None or opponent is None:
        return None
    if finished:
        finished_at = facts.ended_at or facts.last_row_at or facts.archived_at
    else:
        finished_at = facts.archived_at
    settings = facts.agent_settings.get(opponent)
    return GameResult(
        game_id=game_id,
        player=player,
        opponent=opponent,
        finished_at=finished_at or datetime.now(UTC),
        winner=facts.winner,
        drawn=facts.drawn,
        abandoned=not finished,
        owner_user_id=facts.owner_user_id,
        match_id=facts.match_id,
        game_number=facts.game_number,
        deck=_deck(facts, player),
        opponent_deck=_deck(facts, opponent),
        ai_model=settings.model if settings else None,
        ai_effort=settings.effort if settings else None,
        on_the_play=facts.first_player,
        turns=facts.turns or None,
        started_at=facts.created_at,
    )


def _deck(facts: ResultFacts, player: str) -> SeatDeck:
    kept = facts.seat_decks.get(player)
    if kept is not None:
        return kept
    text = facts.decklists.get(player)
    return user_decks.seat_deck(text) if text else SeatDeck()


def record(game_id: str) -> None:
    """Write this game's row if it is due and missing. Never raises: the game goes on."""
    try:
        facts = store.result_facts(game_id)
        result = result_of(game_id, facts) if facts else None
        if result is not None:
            store.add_game_result(result)
    except Exception:
        logger.exception("no result row for game %s", game_id)


def fill() -> None:
    """Rows for the games stored before this, or missed by a restart; safe to repeat."""
    try:
        game_ids = store.game_ids_without_result()
    except Exception:
        logger.exception("the result fill did not start")
        return
    for game_id in game_ids:
        record(game_id)


def with_fill(inner: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """`inner`'s lifespan, plus the fill in a thread of its own so the start does not wait."""

    @asynccontextmanager
    async def lifespan(app: Any) -> AsyncIterator[Any]:
        threading.Thread(target=fill, name="result-fill", daemon=True).start()
        async with inner(app) as state:
            yield state

    return lifespan


def outcome(result: GameResult) -> str:
    if result.abandoned:
        return "abandoned"
    if result.drawn:
        return "drawn"
    return "won" if result.winner == result.player else "lost"


def minutes(result: GameResult) -> float | None:
    if result.started_at is None:
        return None
    return (result.finished_at - result.started_at).total_seconds() / 60


def select(
    rows: Iterable[GameResult],
    *,
    deck: str | None = None,
    opponent_deck: str | None = None,
    days: int | None = None,
) -> list[GameResult]:
    """A deck is named by its fingerprint: equal lists are one deck, renamed or not."""
    since = datetime.now(UTC) - timedelta(days=days) if days else None
    return [
        r
        for r in rows
        if (deck is None or r.deck.deck_fingerprint == deck)
        and (opponent_deck is None or r.opponent_deck.deck_fingerprint == opponent_deck)
        and (since is None or r.finished_at >= since)
    ]


def deck_names(decks: Iterable[SeatDeck]) -> dict[str | None, str | None]:
    """Fingerprint to name, the first name met winning: pass the newest first."""
    names: dict[str | None, str | None] = {}
    for deck in decks:
        names[deck.deck_fingerprint] = names.get(deck.deck_fingerprint) or deck.deck_name
    return names


def _tally(rows: list[GameResult]) -> dict[str, int]:
    return {"games": len(rows), "wins": sum(outcome(r) == "won" for r in rows)}


def _grouped(rows: list[GameResult], key: Callable[[GameResult], Any]) -> list[tuple[Any, list]]:
    """Largest group first."""
    groups: dict[Any, list[GameResult]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return sorted(groups.items(), key=lambda item: (-len(item[1]), str(item[0])))


def likely_range(wins: int, games: int) -> tuple[float | None, float | None]:
    """The 95% Wilson interval of the true win rate."""
    if not games:
        return None, None
    z, p = 1.96, wins / games
    scale = 1 + z * z / games
    centre = p + z * z / (2 * games)
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games))
    return (centre - half) / scale, (centre + half) / scale


def _average(values: list[float]) -> dict[str, Any]:
    return {"games": len(values), "average": sum(values) / len(values) if values else None}


def _over_time(rows: list[GameResult], days: int | None) -> list[dict[str, Any]]:
    """Calendar months (UTC) from the first game on; within a period, equal steps up to now."""
    now = datetime.now(UTC)
    if days:
        step = timedelta(days=1 if days <= 7 else math.ceil(days / 6))
        count = math.ceil(timedelta(days=days) / step)
        starts = [now - timedelta(days=days) + step * i for i in range(count)]
    elif rows:
        month = min(r.finished_at for r in rows).astimezone(UTC)
        month = month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        starts = []
        while month <= now:
            starts.append(month)
            month = (month + timedelta(days=32)).replace(day=1)
    else:
        return []
    ends = [*starts[1:], datetime.max.replace(tzinfo=UTC)]
    return [
        {"start": start, **_tally([r for r in rows if start <= r.finished_at < end])}
        for start, end in zip(starts, ends, strict=True)
    ]


def statistics(rows: list[GameResult], days: int | None = None) -> dict[str, Any]:
    """`rows` newest first, already filtered. Abandoned games count nowhere."""
    rows = [r for r in rows if not r.abandoned]
    overall = _tally(rows)
    low, high = likely_range(overall["wins"], overall["games"])
    mine = deck_names(r.deck for r in rows)
    theirs = deck_names(r.opponent_deck for r in rows)
    started = [r for r in rows if r.on_the_play is not None]
    return {
        "overall": {
            **overall,
            "draws": sum(r.drawn for r in rows),
            "low": low,
            "high": high,
        },
        "over_time": _over_time(rows, days),
        "by_deck": [
            {"deck": key, "name": mine[key], **_tally(group)}
            for key, group in _grouped(rows, lambda r: r.deck.deck_fingerprint)
        ],
        "by_opponent_deck": [
            {"deck": key, "name": theirs[key], **_tally(group)}
            for key, group in _grouped(rows, lambda r: r.opponent_deck.deck_fingerprint)
        ],
        "matchups": [
            {"deck": mine_key, "opponent_deck": their_key, **_tally(group)}
            for (mine_key, their_key), group in _grouped(
                rows, lambda r: (r.deck.deck_fingerprint, r.opponent_deck.deck_fingerprint)
            )
        ],
        "by_model": [
            {"model": model, "effort": effort, **_tally(group)}
            for (model, effort), group in _grouped(rows, lambda r: (r.ai_model, r.ai_effort))
            if model is not None
        ],
        "on_the_play": _tally([r for r in started if r.on_the_play == r.player]),
        "on_the_draw": _tally([r for r in started if r.on_the_play != r.player]),
        "turns": _average([r.turns for r in rows if r.turns]),
        "minutes": _average([m for r in rows if (m := minutes(r)) is not None]),
    }
