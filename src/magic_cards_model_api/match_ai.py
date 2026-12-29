"""The AI between two games of a match: one short question to the seat Session that just
played, and its answer.

The answer is the AI's `match_sideboardings` row for the coming game. Without one (refused,
late, or nobody to ask) it keeps the list of its last game and plays first.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Literal

from . import matches, seat_brief
from .decks import parse_decklist
from .play_records import Match
from .scryfall import name_faces
from .store import store

#: How long after a game ended the AI's answer still counts.
ANSWER_SECONDS = 180

Answer = Literal["awaited", "arrived", "fallback"]
#: game_id -> when it was first seen over with its end not yet written.
_unended: dict[str, datetime] = {}


def state(match: Match, played: list[matches.MatchGame]) -> Answer | None:
    """Where the AI's answer for the coming game stands; `None` without an AI."""
    from .ai_seat import ai_seat_mode

    seat = matches.opponent_seat(match)
    if seat.ai is None:
        return None
    number = played[-1].number + 1
    if any(
        (row.game_number, row.player) == (number, seat.player)
        for row in store.match_sideboardings(match.id)
    ):
        return "arrived"
    # The end is written just after the winning move; should it never be, the wait still ends.
    ended = played[-1].ended_at or _unended.setdefault(played[-1].game_id, datetime.now(UTC))
    awaited = (
        number not in match.options.get("ai_fallback", [])
        and ai_seat_mode() == "session"
        and (datetime.now(UTC) - ended).total_seconds() < ANSWER_SECONDS
    )
    return "awaited" if awaited else "fallback"


def _open(game_id: str, player: str) -> tuple[Match, list[matches.MatchGame]] | None:
    """The match and its games while `player`'s answer after `game_id` is awaited."""
    slot = store.game_match(game_id)
    match = store.get_match(slot[0]) if slot else None
    if match is None:
        return None
    match = matches.refresh(match)
    if match.status != "playing" or matches.opponent_seat(match).player != player:
        return None
    played = matches.games(match.id)
    if not played or played[-1].game_id != game_id or not played[-1].finished:
        return None
    return (match, played) if state(match, played) == "awaited" else None


def question(game_id: str, player: str) -> str | None:
    """What to ask the seat of `game_id`; `None` when no answer is awaited."""
    found = _open(game_id, player)
    if found is None:
        return None
    match, played = found
    return seat_brief.sideboard_question(
        game_number=played[-1].number + 1,
        chooses=matches.chooser(match, played) == player,
        seconds=ANSWER_SECONDS,
    )


def give_up(game_id: str, player: str) -> None:
    """Stop waiting for an answer that will not count."""
    found = _open(game_id, player)
    if found is None:
        return
    match, played = found
    numbers = [*match.options.get("ai_fallback", []), played[-1].number + 1]
    store.update_match(match.id, options={**match.options, "ai_fallback": numbers})


def _swapped(current: str, cards_out: str, cards_in: str) -> str:
    """`current` with the swaps made; `ValueError` for swaps it can not make."""
    main, side = (Counter({name: n for n, name in board}) for board in parse_decklist(current))
    names = {name_faces(name)[0]: name for name in [*main, *side]}

    def named(text: str, board: Counter[str]) -> Counter[str]:
        found: Counter[str] = Counter()
        for part in parse_decklist(text):
            for count, name in part:
                held = names.get(name_faces(name)[0])
                if held is None:
                    raise ValueError(f"{name} is not in your deck")
                found[held] += count
        if short := found - board:
            raise ValueError(f"not that many to move: {', '.join(short)}")
        return found

    out, into = named(cards_out, main), named(cards_in, side)
    lines = [f"{n} {name}" for name, n in (main - out + into).items()]
    if rest := side - into + out:
        lines += ["", "Sideboard", *(f"{n} {name}" for name, n in rest.items())]
    return "\n".join(lines)


def answer(
    game_id: str, player: str, cards_out: str, cards_in: str, play_first: bool | None
) -> str:
    """The seat's one answer: stored when legal, else the fallback."""
    from . import matches_api

    slot = store.game_match(game_id)
    refused = "refused: no question is open for you. Stop now."
    if slot is None:
        return refused
    with matches_api._locks[slot[0]]:
        found = _open(game_id, player)
        if found is None:
            return refused
        match, played = found
        seat = matches.opponent_seat(match)
        try:
            text = _swapped(matches_api._next_list(match, played, seat), cards_out, cards_in)
        except ValueError as exc:
            problem = str(exc)
        else:
            problems = matches_api.sideboarding_problems(seat.decklist, text)
            problem = "; ".join(p["message"] for p in problems)
        if problem:
            give_up(game_id, player)
            return f"refused: {problem}. You keep your deck and play first. Stop now."
        store.put_match_sideboarding(
            match.id,
            played[-1].number + 1,
            player,
            decklist=text,
            on_the_play=play_first if matches.chooser(match, played) == player else None,
        )
    return "filed. Stop now."
