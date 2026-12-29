"""A best of three: its score, who chooses next, and what stays closed while it runs.

The games are the only record of what happened; the stored match only remembers that it
ended. A match ends when a player has two wins (a drawn game counts for nobody), when it is
left, or when its latest game is ended without a result.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from . import audit, oidc, session_seats, visibility
from .play_records import Match, MatchSeat
from .store import store

BEST_OF = 3
WINS_NEEDED = BEST_OF // 2 + 1
CLOSED = "this opens when the match is over"
#: How long a match keeps its places with no sign of its player.
IDLE_SECONDS = 1800.0

#: Rows of the opponent's own post-game words, which can name cards it holds.
_OWN_WORDS = frozenset(
    {
        audit.REFLECTION_ACTION,
        audit.AI_REVIEW_ACTION,
        audit.AI_REVIEW_FAILED_ACTION,
        audit.PLAYS_OUTCOME_ACTION,
        audit.PLAYS_OUTCOME_FOLLOWUP_ACTION,
        audit.PROBLEM_ACTION,
    }
)


@dataclass(frozen=True)
class MatchGame:
    number: int
    game_id: str
    winner: str | None
    drawn: bool
    abandoned: bool
    turns: int | None
    ended_at: datetime | None

    @property
    def finished(self) -> bool:
        return self.drawn or self.winner is not None


def player_seat(match: Match) -> MatchSeat:
    """The human the match is for: the first seat named that is no AI seat."""
    name = match.options["player"]
    return next(seat for seat in match.seats if seat.player == name)


def opponent_seat(match: Match) -> MatchSeat:
    name = match.options["player"]
    return next(seat for seat in match.seats if seat.player != name)


def games(match_id: str) -> list[MatchGame]:
    found = []
    for number, game_id in store.match_games(match_id):
        facts = store.result_facts(game_id)
        if facts is None:
            continue
        finished = facts.drawn or facts.winner is not None
        found.append(
            MatchGame(
                number=number,
                game_id=game_id,
                winner=facts.winner,
                drawn=facts.drawn,
                abandoned=not finished and facts.archived_at is not None,
                turns=facts.turns or None,
                ended_at=facts.ended_at or facts.archived_at,
            )
        )
    return found


def wins(played: list[MatchGame]) -> Counter[str]:
    return Counter(game.winner for game in played if game.winner is not None)


def chooser(match: Match, played: list[MatchGame]) -> str | None:
    """Who chooses play or draw next; `None` for a random first player. The loser of the
    last game that had one, so a drawn game leaves the choice where it was."""
    found = None
    for game in played:
        if game.winner is not None:
            found = next(seat.player for seat in match.seats if seat.player != game.winner)
    return found


def refresh(match: Match, played: list[MatchGame] | None = None) -> Match:
    """Store that a running match has ended, if its games say so."""
    if match.status != "playing":
        return match
    played = games(match.id) if played is None else played
    winner = next((name for name, won in wins(played).items() if won >= WINS_NEEDED), None)
    if winner is not None:
        status = "over"
    elif played and played[-1].abandoned:
        status = "abandoned"
    else:
        return match
    ended = played[-1].ended_at or datetime.now(UTC)
    return (
        store.update_match(
            match.id, status=status, winner=winner, finished_at=ended, held_pool=None
        )
        or match
    )


def holding(match: Match) -> list[str]:
    """The pools `match` holds a place in (the AI's, and the buddy's). Frees them once the
    match ended or nothing was heard of its player for `IDLE_SECONDS`."""
    match = refresh(match)
    if match.held_pool is None:
        return []
    signs = [(match.seen_at or match.created_at).timestamp()]
    played = games(match.id)
    if played:
        latest = played[-1]
        # A finished game's later rows (reviews, notes) are no sign of the player.
        if not latest.finished:
            signs.append(session_seats.moved_at_of(latest.game_id))
        elif latest.ended_at is not None:
            signs.append(latest.ended_at.timestamp())
    if match.status != "playing" or datetime.now(UTC).timestamp() - max(signs) >= IDLE_SECONDS:
        store.update_match(match.id, held_pool=None)
        return []
    return match.held_pool.split(",")


def held_places(pool: str, seated: list[str]) -> int:
    """How many places of `pool` matches hold that have no seat among the games `seated`."""
    return sum(
        holding(match).count(pool)
        for match in store.matches_holding_places()
        if not set(seated) & {game_id for _, game_id in store.match_games(match.id)}
    )


def _running_opponent(game_id: str) -> MatchSeat | None:
    slot = store.game_match(game_id)
    match = store.get_match(slot[0]) if slot else None
    if match is None or refresh(match).status != "playing":
        return None
    return opponent_seat(match)


def closed_opponent(game_id: str) -> str | None:
    """The opponent in this game while its match runs, whose list, hand and finished games
    stay closed to everyone but itself and the admin; `None` otherwise."""
    seat = _running_opponent(game_id)
    return seat.player if seat else None


def withheld_seat(game_id: str) -> str | None:
    """The AI opponent of a running match, whose seat id would open all of the above, so it
    is handed to nobody. A human opponent's id is the link the owner sends; the home network
    test build (`MCM_TEST_USER`) finds its practice opponent's id in the lobby."""
    seat = _running_opponent(game_id)
    if seat is None or seat.ai is None or os.environ.get(oidc.TEST_USER_ENV):
        return None
    return seat.player


def closed_to(game_id: str, viewer: visibility.Viewer) -> bool:
    opponent = closed_opponent(game_id)
    return opponent is not None and viewer is not visibility.ADMIN and viewer != opponent


Redact = Callable[[dict[str, Any], visibility.Viewer], dict[str, Any] | None]


def words_closed_to(game_id: str, viewer: visibility.Viewer) -> str | None:
    """Whose own words `viewer` may not read while the game's match runs: the opponent's, and
    for the opponent those of the match's player. `None` outside a running match."""
    opponent = closed_opponent(game_id)
    if opponent is None or viewer != opponent:
        return opponent
    match = store.get_match(store.game_match(game_id)[0])
    return player_seat(match).player


def without_words_of(opponent: str, redact: Redact) -> Redact:
    def cut(entry: dict[str, Any], viewer: visibility.Viewer) -> dict[str, Any] | None:
        by = (entry.get("detail") or {}).get("player")
        if by == opponent and entry.get("action") in _OWN_WORDS:
            return None
        return redact(entry, viewer)

    return cut


def standing(match_id: str) -> dict[str, Any] | None:
    """Where a match stands, from its player's side."""
    match = store.get_match(match_id)
    if match is None:
        return None
    played = games(match_id)
    match = refresh(match, played)
    won = wins(played)
    return {
        "best_of": match.best_of,
        "status": {"playing": "running", "over": "finished"}.get(match.status, match.status),
        "wins": won[player_seat(match).player],
        "losses": won[opponent_seat(match).player],
    }


def tally(
    owner_user_id: str,
    *,
    deck: str | None = None,
    opponent_deck: str | None = None,
    days: int | None = None,
) -> dict[str, int]:
    since = datetime.now(UTC) - timedelta(days=days) if days else None
    decided = [
        match
        for match in (refresh(m) for m in store.list_matches(owner_user_id))
        if match.status == "over"
        and (deck is None or player_seat(match).deck.deck_fingerprint == deck)
        and (opponent_deck is None or opponent_seat(match).deck.deck_fingerprint == opponent_deck)
        and (since is None or match.finished_at >= since)
    ]
    return {
        "matches": len(decided),
        "wins": sum(match.winner == match.options["player"] for match in decided),
    }
