"""Whether a session pool has a place for one more AI seat or buddy, and if not, about when.

The answer names no game, player or deck: it goes to anybody who asks the lobby. A pool that
cannot be read counts as open, so an outage of this check never blocks a game.
"""

from __future__ import annotations

import logging
import math
import re
import statistics
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from . import matches, session_seats
from .repository import GameUnloadable
from .store import store

logger = logging.getLogger(__name__)

#: Turns are the engine's `turn_number`: a round, in which every player has a turn.
_DEFAULT_TURNS = 8
_SAMPLE, _MIN_SAMPLE = 20, 5
_MINUTES_PER_TURN = 6.0
_TURNS_WHEN_OVERDUE = 2
_NOTE_MINUTES = 3.0
_QUIET_SECONDS = 600.0


class Places(BaseModel):
    reason: Literal["full", "no_buddy", "weekly_limit"] | None = None
    """Why no game can start now; `None` when one can."""
    running: int | None = None
    places: int | None = None
    """Both `None` when the pool could not be read."""
    turn: int | None = None
    """The turn of the game expected to free a place first."""
    minutes: int | None = None
    """About how long until then; `None` when no running game says."""
    resets_at: str | None = None
    """When the weekly limit resets."""


@contextmanager
def hold(
    pools: Sequence[str], buddies: int, *, keep: bool = True, own: Sequence[str] = ()
) -> Iterator[Places]:
    """Claim one place in each of `pools` and `buddies` places in the buddy pool, until the
    block ends. With `keep=False` only look. Yields the first refusal, or the first pool's
    numbers. `own` names the pools where the caller's match already holds its place: nothing
    is claimed there, and only the weekly limit can refuse."""
    if not pools and not buddies:
        yield Places()
        return
    seats = session_seats.manager()
    wanted = [(pool, "full") for pool in pools] + [(seats.buddy_pool, "no_buddy")] * buddies
    claimed: list[str] = []
    held = list(own)
    try:
        answer: Places | None = None
        for pool, refusal in wanted:
            mine = pool in held
            if mine:
                held.remove(pool)
            one = _take(seats, pool, refusal, keep and not mine, mine)
            if one.reason is not None:
                answer = one
                break
            if keep and not mine and one.places is not None:
                claimed.append(pool)
            answer = answer or one
        yield answer or Places()
    finally:
        for pool in claimed:
            seats.release(pool)


def _take(
    seats: session_seats.SessionSeats,
    pool: str,
    refusal: Literal["full", "no_buddy"],
    keep: bool,
    mine: bool,
) -> Places:
    try:
        found = seats.read_pool(pool)
        limit = int(found["spec"]["maxSessions"])
        status = found.get("status") or {}
        reported = int(status.get("running") or 0) + int(status.get("queued") or 0)
        conditions = {c.get("type"): c for c in status.get("conditions") or []}
        usage = conditions.get("WithinUsageLimit", {})
        spent = usage.get("status") == "False"
        resets = re.search(r"resets (\S+Z)", usage.get("message") or "")
    except Exception as exc:  # noqa: BLE001 - an unreadable pool never blocks a game
        logger.warning("pool %s could not be read (%s)", pool, type(exc).__name__)
        return Places()
    idle = matches.held_places(pool, seats.games_in(pool))
    taken, free = seats.claim(pool, limit, reported, keep=keep and not spent, held=idle)
    answer = Places(running=min(taken, limit), places=limit)
    if spent:
        answer.reason = "weekly_limit"
        answer.resets_at = resets.group(1) if resets else None
    elif not free and not mine:
        answer.reason = refusal
        answer.turn, answer.minutes = _next_free(seats, pool)
    return answer


def _next_free(seats: session_seats.SessionSeats, pool: str) -> tuple[int | None, int | None]:
    """`(turn, minutes)` of the game in `pool` expected to end first, rounded up to 5 minutes."""
    now = time.time()
    typical = _typical_turns()
    rests: list[tuple[float, int]] = []
    for game_id in seats.games_in(pool):
        try:
            with store.locked(game_id) as game:
                over = game.is_over
                turn = game.turn.turn_number if game.turn else 0
            created = datetime.fromisoformat(store.created_at(game_id) or "").timestamp()
        except (KeyError, GameUnloadable, ValueError):
            continue
        if over:
            rests.append((_NOTE_MINUTES, turn))
        elif now - (session_seats.moved_at_of(game_id) or created) <= _QUIET_SECONDS:
            pace = (now - created) / 60 / turn if turn >= 3 else _MINUTES_PER_TURN
            left = typical - turn
            rests.append(((left if left > 0 else _TURNS_WHEN_OVERDUE) * pace, turn))
    if not rests:
        return None, None
    minutes, turn = min(rests)
    return turn, 5 * math.ceil(round(minutes, 1) / 5)  # 40.0000001 is 40, not 45


def _typical_turns() -> float:
    """The median length of the last finished AI games, the default while there are few."""
    try:
        turns = store.finished_ai_turns(_SAMPLE)
    except Exception as exc:  # noqa: BLE001 - a rough estimate beats a failed answer
        logger.warning("finished games could not be read (%s)", type(exc).__name__)
        return _DEFAULT_TURNS
    return statistics.median(turns) if len(turns) >= _MIN_SAMPLE else _DEFAULT_TURNS
