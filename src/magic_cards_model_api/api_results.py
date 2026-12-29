"""Past matches of one login: the history list and the statistics."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from . import matches, oidc, results
from .play_records import GameResult, SeatDeck
from .store import store

router = APIRouter(prefix="/api/me", tags=["results"])

Days = Query(None, ge=1, le=3650)


class ResultDeck(BaseModel):
    deck: str | None
    """The list's fingerprint, what the deck filters take."""
    name: str | None


class PastMatch(BaseModel):
    best_of: int
    status: Literal["running", "finished", "abandoned"]
    wins: int
    losses: int


class PastGame(BaseModel):
    game_id: str
    player: str
    opponent: str
    outcome: Literal["won", "lost", "drawn", "abandoned"]
    finished_at: datetime
    turns: int | None
    minutes: float | None
    deck: ResultDeck
    opponent_deck: ResultDeck
    ai_model: str | None
    ai_effort: str | None
    on_the_play: bool | None
    match_id: str | None
    game_number: int | None
    match: PastMatch | None
    """The match as a whole, so that one still running does not read as won or lost;
    `None` for a single game."""


class PastGameSetup(BaseModel):
    """What New game needs to play a past game again."""

    player: str
    opponent: str
    opponent_ai: bool
    buddy: bool | None
    """Whether `player` had a buddy; `None` for a game that did not record it."""
    decklist: str | None
    """As it was played, like `opponent_decklist`; `None` where none is stored."""
    opponent_decklist: str | None
    closed: str | None
    """Why `opponent_decklist` is not handed out."""


class PastGamesResponse(BaseModel):
    results: list[PastGame]
    total: int
    decks: list[ResultDeck]
    """Every deck played with and against, whatever the filters."""
    opponent_decks: list[ResultDeck]


class Tally(BaseModel):
    games: int
    wins: int


class Overall(Tally):
    draws: int
    low: float | None
    high: float | None


class Bucket(Tally):
    start: datetime


class DeckTally(Tally, ResultDeck):
    pass


class Matchup(Tally):
    deck: str | None
    opponent_deck: str | None


class ModelTally(Tally):
    model: str
    effort: str | None


class Average(BaseModel):
    games: int
    average: float | None


class MatchTally(BaseModel):
    matches: int
    wins: int


class StatisticsResponse(BaseModel):
    overall: Overall
    matches: MatchTally
    """Matches that were won or lost; one that was left counts nowhere."""
    over_time: list[Bucket]
    by_deck: list[DeckTally]
    by_opponent_deck: list[DeckTally]
    matchups: list[Matchup]
    by_model: list[ModelTally]
    on_the_play: Tally
    on_the_draw: Tally
    turns: Average
    minutes: Average


def _deck(deck: SeatDeck) -> dict[str, Any]:
    return {"deck": deck.deck_fingerprint, "name": deck.deck_name}


def _options(decks: list[SeatDeck]) -> list[dict[str, Any]]:
    return [
        {"deck": key, "name": name}
        for key, name in results.deck_names(decks).items()
        if key is not None
    ]


def _past_game(row: GameResult) -> dict[str, Any]:
    return {
        "game_id": row.game_id,
        "player": row.player,
        "opponent": row.opponent,
        "outcome": results.outcome(row),
        "finished_at": row.finished_at,
        "turns": row.turns,
        "minutes": results.minutes(row),
        "deck": _deck(row.deck),
        "opponent_deck": _deck(row.opponent_deck),
        "ai_model": row.ai_model,
        "ai_effort": row.ai_effort,
        "on_the_play": None if row.on_the_play is None else row.on_the_play == row.player,
        "match_id": row.match_id,
        "game_number": row.game_number,
    }


@router.get("/results", response_model=PastGamesResponse)
def past_games(
    request: Request,
    deck: str | None = None,
    opponent_deck: str | None = None,
    days: int | None = Days,
    outcome: Literal["won", "lost", "drawn", "abandoned"] | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    rows = store.list_game_results(oidc.require_sub(request))
    found = results.select(rows, deck=deck, opponent_deck=opponent_deck, days=days)
    if outcome is not None:
        found = [r for r in found if results.outcome(r) == outcome]
    page = found[offset : offset + limit]
    standings = {m: matches.standing(m) for m in {r.match_id for r in page} if m}
    return {
        "results": [{**_past_game(r), "match": standings.get(r.match_id)} for r in page],
        "total": len(found),
        "decks": _options([r.deck for r in rows]),
        "opponent_decks": _options([r.opponent_deck for r in rows]),
    }


@router.get("/results/{game_id}", response_model=PastGameSetup)
def past_game_setup(game_id: str, request: Request) -> dict[str, Any]:
    """Both lists of one of the login's own past games. Another login's game is as unknown
    as one that never was."""
    rows = store.list_game_results(oidc.require_sub(request))
    row = next((r for r in rows if r.game_id == game_id), None)
    if row is None:
        raise KeyError(f"no game {game_id}")
    facts = store.result_facts(game_id)
    lists = facts.decklists if facts else {}
    closed = matches.closed_opponent(game_id) is not None
    return {
        "player": row.player,
        "opponent": row.opponent,
        "opponent_ai": facts is not None and row.opponent in facts.ai_players,
        "buddy": None if facts is None or facts.buddies is None else row.player in facts.buddies,
        "decklist": lists.get(row.player),
        "opponent_decklist": None if closed else lists.get(row.opponent),
        "closed": "The opponent's list stays closed while the match runs." if closed else None,
    }


@router.get("/statistics", response_model=StatisticsResponse)
def statistics(
    request: Request,
    deck: str | None = None,
    opponent_deck: str | None = None,
    days: int | None = Days,
) -> dict[str, Any]:
    sub = oidc.require_sub(request)
    rows = store.list_game_results(sub)
    found = results.select(rows, deck=deck, opponent_deck=opponent_deck, days=days)
    return {
        **results.statistics(found, days),
        "matches": matches.tally(sub, deck=deck, opponent_deck=opponent_deck, days=days),
    }
