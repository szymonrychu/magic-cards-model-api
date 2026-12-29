"""Best of three: create, read, sideboard, choose, next game, leave, rematch.

The routes of one match take the login that owns it, or `uid`, the human's seat uid of any
of its games. The opponent's list is in none of their answers.

The AI's side (`match_ai`) is the opponent's own `match_sideboardings` row for the coming
game: `decklist` (checked with `sideboarding_problems`) and, when it chooses, `on_the_play`.
Without the row it keeps the list of its last game and plays first. A match holds the places
of its AI and buddy from its first game on (`matches.holding`).
"""

from __future__ import annotations

import os
import threading
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import ai_seat, audit, lobby, match_ai, matches, oidc, scryfall, session_seats
from .agent_settings import AgentSettings
from .api_results import ResultDeck
from .decks import parse_decklist
from .decks_api import (
    NewUiGame,
    NewUiPlayer,
    SlotTaken,
    api_client,
    own_deck_texts,
    start_lobby_game,
)
from .play_records import Match, MatchSeat, MatchSideboarding, SeatDeck
from .repository import RECENT_RECORDS_WINDOW
from .schemas import DeckText, RequestModel
from .store import store

router = APIRouter(prefix="/api", tags=["matches"])

#: One start at a time per match in this process; across processes the unique index on
#: (match, game number) decides.
_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


class MatchGameView(BaseModel):
    game_number: int
    game_id: str
    outcome: Literal["won", "lost", "drawn", "abandoned"] | None
    """`None` while it is played."""
    turns: int | None


class MatchSummary(BaseModel):
    match_id: str
    best_of: int
    status: Literal["playing", "between", "won", "lost", "abandoned"]
    player: str
    opponent: str
    ai: bool
    """Whether the opponent is an AI seat."""
    wins: int
    losses: int
    draws: int
    deck: ResultDeck
    opponent_deck: ResultDeck
    created_at: datetime
    finished_at: datetime | None
    games: list[MatchGameView]


class MatchView(MatchSummary):
    game_id: str | None
    """The latest game."""
    seat_uid: str | None
    """The human's seat in the latest game."""
    advisor_uid: str | None
    next_game_number: int | None
    """Set between games, as are the four fields below."""
    chooser: str | None
    """Who chooses play or draw; `None`: random."""
    on_the_play: bool | None
    """The human's stored choice."""
    opponent_on_the_play: bool | None
    """The opponent's choice, once it has one."""
    decklist: str | None
    """The human's 60 and 15 for the next game."""
    registered_decklist: str
    """The human's 60 and 15 as the match was started with."""
    ai_answer: match_ai.Answer | None
    """Between games against an AI: whether its swaps and choice are still awaited, here, or
    given up (it keeps its deck and plays first)."""


class MatchesResponse(BaseModel):
    matches: list[MatchSummary]


class MatchReview(BaseModel):
    game_id: str
    game_number: int
    text: str | None
    """The human's review; `None` while there is none."""
    failed: bool


class GameNumber(RequestModel):
    game_number: int


class Sideboarding(GameNumber):
    decklist: DeckText


class PlayOrDraw(GameNumber):
    on_the_play: bool


def _cards(text: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for board in parse_decklist(text):
        for count, name in board:
            found["/".join(scryfall.name_faces(name))] += count
    return found


def sideboarding_problems(registered: str, text: str) -> list[dict[str, Any]]:
    """Why `text` may not replace the registered list between games; empty when it may."""
    check = api_client.validate_decklist(text)
    if not check["valid"]:
        return check["errors"]
    if _cards(text) != _cards(registered):
        return [{"card": None, "message": "not the same 75 cards"}]
    return []


def _uids(game_id: str) -> dict[str, str]:
    archived = store.archived(game_id)
    return archived.seat_uids if archived else store.seat_uids(game_id)


def _seat_uid(game_id: str, player: str) -> str | None:
    return next((uid for uid, name in _uids(game_id).items() if name == player), None)


def _held(agents: dict[str, AgentSettings], buddy: bool) -> str | None:
    """The pools a match holds once a game of it has started."""
    if ai_seat.ai_seat_mode() != session_seats.MECHANISM:
        return None
    pools = session_seats.pools_from_env(os.environ)
    wanted = [pools[(agent.model, agent.effort)] for agent in agents.values()]
    if buddy:
        wanted.append(session_seats.manager().buddy_pool)
    return ",".join(wanted) or None


def _sign_of_life(match: Match) -> None:
    """The player did something (reading does not count). A place already freed stays freed."""
    matches.holding(match)
    store.update_match(match.id, seen_at=datetime.now(UTC))


def _match_for(request: Request, match_id: str, uid: str | None) -> Match:
    match = store.get_match(match_id)
    if match is not None:
        if match.owner_user_id is not None:
            user = oidc.current_user(request)
            if user is not None and user.sub == match.owner_user_id:
                return matches.refresh(match)
        player = match.options["player"]
        if uid and any(_uids(g).get(uid) == player for _, g in store.match_games(match_id)):
            return matches.refresh(match)
    raise KeyError(f"no match {match_id}")


def _deck(deck: SeatDeck) -> dict[str, Any]:
    return {"deck": deck.deck_fingerprint, "name": deck.deck_name}


def _status(match: Match, played: list[matches.MatchGame]) -> str:
    if match.status == "over":
        return "won" if match.winner == match.options["player"] else "lost"
    if match.status == "playing" and played and played[-1].finished:
        return "between"
    return match.status


def _outcome(game: matches.MatchGame, player: str) -> str | None:
    if game.drawn:
        return "drawn"
    if game.winner is not None:
        return "won" if game.winner == player else "lost"
    return "abandoned" if game.abandoned else None


def _summary(match: Match, played: list[matches.MatchGame]) -> dict[str, Any]:
    mine, theirs = matches.player_seat(match), matches.opponent_seat(match)
    won = matches.wins(played)
    return {
        "match_id": match.id,
        "best_of": match.best_of,
        "status": _status(match, played),
        "player": mine.player,
        "opponent": theirs.player,
        "ai": theirs.ai is not None,
        "wins": won[mine.player],
        "losses": won[theirs.player],
        "draws": sum(game.drawn for game in played),
        "deck": _deck(mine.deck),
        "opponent_deck": _deck(theirs.deck),
        "created_at": match.created_at,
        "finished_at": match.finished_at,
        "games": [
            {
                "game_number": game.number,
                "game_id": game.game_id,
                "outcome": _outcome(game, mine.player),
                "turns": game.turns,
            }
            for game in played
        ],
    }


def _row(match: Match, game_number: int, player: str) -> MatchSideboarding | None:
    return next(
        (
            row
            for row in store.match_sideboardings(match.id)
            if (row.game_number, row.player) == (game_number, player)
        ),
        None,
    )


def _next_list(match: Match, played: list[matches.MatchGame], seat: MatchSeat) -> str:
    """What `seat` brought into the coming game, else what it played last."""
    row = _row(match, played[-1].number + 1, seat.player)
    if row is not None and row.decklist is not None:
        return row.decklist
    # Not `store.decklists`: the game may have been ended from the lobby since.
    facts = store.result_facts(played[-1].game_id)
    return (facts.decklists.get(seat.player) if facts else None) or seat.decklist


def _view(match: Match) -> dict[str, Any]:
    played = matches.games(match.id)
    mine, theirs = matches.player_seat(match), matches.opponent_seat(match)
    latest = played[-1].game_id if played else None
    view = {
        **_summary(match, played),
        "game_id": latest,
        "seat_uid": _seat_uid(latest, mine.player) if latest else None,
        "advisor_uid": next(
            (
                uid
                for uid, advisor in store.advisor_uids(latest).items()
                if advisor.player == mine.player
            ),
            None,
        )
        if latest
        else None,
        "next_game_number": None,
        "chooser": None,
        "on_the_play": None,
        "opponent_on_the_play": None,
        "decklist": None,
        "registered_decklist": mine.decklist,
        "ai_answer": None,
    }
    if view["status"] == "between":
        number = played[-1].number + 1
        chooser = matches.chooser(match, played)
        own, other = _row(match, number, mine.player), _row(match, number, theirs.player)
        view |= {
            "next_game_number": number,
            "chooser": chooser,
            "on_the_play": own.on_the_play if own and chooser == mine.player else None,
            "opponent_on_the_play": (
                other.on_the_play if other and chooser == theirs.player else None
            ),
            "decklist": _next_list(match, played, mine),
            "ai_answer": match_ai.state(match, played),
        }
    return view


def _between(match: Match, game_number: int) -> list[matches.MatchGame]:
    played = matches.games(match.id)
    if _status(match, played) != "between" or game_number != played[-1].number + 1:
        raise HTTPException(status_code=409, detail=f"not before game {game_number} of this match")
    return played


def _new_match(
    req: NewUiGame,
    owner_user_id: str | None,
    decks: dict[str, SeatDeck],
    options: dict[str, Any],
) -> dict[str, Any]:
    player = next((p.username for p in req.players if not p.ai), None)
    if player is None:
        raise ValueError("a match needs a player who is no AI seat")
    created: list[Match] = []

    def claim(game_id: str, agents: dict[str, AgentSettings]) -> bool:
        match = store.create_match(
            owner_user_id=owner_user_id,
            best_of=matches.BEST_OF,
            seats=[
                MatchSeat(p.username, p.decklist_text, decks[p.username], agents.get(p.username))
                for p in req.players
            ],
            status="playing",
            options={
                **options,
                "player": player,
                "buddy": any(p.buddy for p in req.players),
                "chosen": {p.username: [p.model, p.effort] for p in req.players},
            },
        )
        created.append(match)
        if not store.set_game_match(game_id, match.id, 1):
            return False
        store.update_match(
            match.id,
            held_pool=_held(agents, match.options["buddy"]),
            seen_at=datetime.now(UTC),
        )
        return True

    start_lobby_game(req, owner_user_id, decks, claim=claim)
    return _view(created[0])


@router.post("/matches", response_model=MatchView)
def create_match(req: NewUiGame, request: Request) -> dict[str, Any]:
    """A best of three and its game 1, from what starts a single game."""
    user = oidc.current_user(request)
    decks = own_deck_texts(req, request)
    return _new_match(req, user.sub if user is not None else None, decks, {})


@router.get("/matches/{match_id}", response_model=MatchView)
def read_match(match_id: str, request: Request, uid: str | None = None) -> dict[str, Any]:
    return _view(_match_for(request, match_id, uid))


@router.get("/me/matches", response_model=MatchesResponse)
def my_matches(request: Request) -> dict[str, Any]:
    found = [matches.refresh(m) for m in store.list_matches(oidc.require_sub(request))]
    return {"matches": [_summary(match, matches.games(match.id)) for match in found]}


@router.put("/matches/{match_id}/sideboarding", response_model=MatchView)
def put_sideboarding(
    match_id: str, req: Sideboarding, request: Request, uid: str | None = None
) -> dict[str, Any]:
    match = _match_for(request, match_id, uid)
    _between(match, req.game_number)
    mine = matches.player_seat(match)
    if problems := sideboarding_problems(mine.decklist, req.decklist):
        raise HTTPException(status_code=422, detail=problems)
    store.put_match_sideboarding(match.id, req.game_number, mine.player, decklist=req.decklist)
    _sign_of_life(match)
    return _view(match)


@router.put("/matches/{match_id}/play-or-draw", response_model=MatchView)
def put_play_or_draw(
    match_id: str, req: PlayOrDraw, request: Request, uid: str | None = None
) -> dict[str, Any]:
    match = _match_for(request, match_id, uid)
    played = _between(match, req.game_number)
    player = match.options["player"]
    if matches.chooser(match, played) != player:
        raise HTTPException(status_code=409, detail="the choice is not yours")
    store.put_match_sideboarding(match.id, req.game_number, player, on_the_play=req.on_the_play)
    _sign_of_life(match)
    return _view(match)


def _start_next(match: Match, number: int, played: list[matches.MatchGame]) -> None:
    mine, theirs = matches.player_seat(match), matches.opponent_seat(match)
    chooser = matches.chooser(match, played)
    on_the_play = None
    if chooser is not None:
        row = _row(match, number, chooser)
        other = theirs.player if chooser == mine.player else mine.player
        on_the_play = other if row is not None and row.on_the_play is False else chooser
    players = []
    for seat in match.seats:
        model, effort = match.options["chosen"][seat.player]
        players.append(
            NewUiPlayer(
                username=seat.player,
                decklist_text=_next_list(match, played, seat),
                ai=seat.ai is not None,
                buddy=match.options["buddy"] and seat.player == mine.player,
                model=model,
                effort=effort,
            )
        )

    def claim(game_id: str, agents: dict[str, AgentSettings]) -> bool:
        if not store.set_game_match(game_id, match.id, number):
            return False
        store.update_match(match.id, held_pool=_held(agents, match.options["buddy"]))
        return True

    try:
        start_lobby_game(
            NewUiGame(players=players),
            match.owner_user_id,
            {seat.player: seat.deck for seat in match.seats},
            on_the_play=on_the_play,
            claim=claim,
            own_places=matches.holding(match),
        )
    except SlotTaken:
        pass
    except HTTPException:
        # The other start may have taken the last place.
        if number not in dict(store.match_games(match.id)):
            raise


@router.post("/matches/{match_id}/next", response_model=MatchView)
def next_game(
    match_id: str, req: GameNumber, request: Request, uid: str | None = None
) -> dict[str, Any]:
    """Start game `game_number`; asked again, it answers with the game already there."""
    match = _match_for(request, match_id, uid)
    with _locks[match.id]:
        _sign_of_life(match)
        match = matches.refresh(store.get_match(match.id))
        if req.game_number not in dict(store.match_games(match.id)):
            played = _between(match, req.game_number)
            if match_ai.state(match, played) == "awaited":
                detail = {
                    "reason": "ai_answer_awaited",
                    "message": "The AI is still sideboarding. Try again in a moment.",
                }
                raise HTTPException(status_code=409, detail=detail)
            _start_next(match, req.game_number, played)
    return _view(match)


@router.post("/matches/{match_id}/leave", response_model=MatchView)
def leave_match(match_id: str, request: Request, uid: str | None = None) -> dict[str, Any]:
    """Leave the match as abandoned, ending a game still being played."""
    match = _match_for(request, match_id, uid)
    with _locks[match.id]:
        match = matches.refresh(store.get_match(match.id))
        if match.status == "playing":
            played = matches.games(match.id)
            match = store.update_match(
                match.id, status="abandoned", finished_at=datetime.now(UTC), held_pool=None
            )
            if played and not played[-1].finished:
                lobby.reset_game(played[-1].game_id, reason="the match was left")
    return _view(match)


@router.post("/matches/{match_id}/rematch", response_model=MatchView)
def rematch(match_id: str, request: Request, uid: str | None = None) -> dict[str, Any]:
    """A new match with the same decks and settings, the AI's model and effort too. Asked
    again while that one runs, it answers with it."""
    old = _match_for(request, match_id, uid)
    if old.status == "playing":
        raise HTTPException(status_code=409, detail="the match is still running")
    with _locks[old.id]:
        for match in store.list_matches(old.owner_user_id):
            again = match.options.get("rematch_of") == old.id
            if again and matches.refresh(match).status == "playing":
                return _view(match)
        players = [
            NewUiPlayer(
                username=seat.player,
                decklist_text=seat.decklist,
                ai=seat.ai is not None,
                buddy=old.options["buddy"] and seat.player == old.options["player"],
                model=old.options["chosen"][seat.player][0],
                effort=old.options["chosen"][seat.player][1],
            )
            for seat in old.seats
        ]
        decks = {seat.player: seat.deck for seat in old.seats}
        return _new_match(
            NewUiGame(players=players), old.owner_user_id, decks, {"rematch_of": old.id}
        )


@router.get("/matches/{match_id}/games/{game_number}/review", response_model=MatchReview)
def review_text(
    match_id: str, game_number: int, request: Request, uid: str | None = None
) -> dict[str, Any]:
    """The text of the human's review of one game, open while the match runs."""
    match = _match_for(request, match_id, uid)
    game_id = dict(store.match_games(match.id)).get(game_number)
    if game_id is None:
        raise KeyError(f"no game {game_number} in this match")
    text, failed = None, False
    for row in store.recent_records(game_id, RECENT_RECORDS_WINDOW):
        payload = row["payload"]
        detail = payload.get("detail") or {}
        if detail.get("player") != match.options["player"]:
            continue
        if payload.get("action") == audit.AI_REVIEW_ACTION:
            text = detail.get("text")
        elif payload.get("action") == audit.AI_REVIEW_FAILED_ACTION:
            failed = True
    return {"game_id": game_id, "game_number": game_number, "text": text, "failed": failed}
