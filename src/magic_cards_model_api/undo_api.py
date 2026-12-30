"""The two routes over `undo.py`: take back a mana ability, cancel a cast."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from . import (
    audit,
    commands,
    engine_api,
    game_access,
    player_control,
    records,
    revision,
    seat_runs,
    undo,
)
from .schemas import ActionOutcome, CancelCastRequest, UndoRequest
from .store import store

router = APIRouter(prefix="/api/games/{game_id}/actions", route_class=game_access.GameAccessRoute)


def _gate(
    game_id: str, action: str, req: UndoRequest | CancelCastRequest, uid: str | None
) -> tuple[str, str]:
    """Who answers for this action, and why this caller may not take it, if so."""
    game = store.get(game_id)
    if game is None:
        raise KeyError(f"no game {game_id}")
    commands.refuse_if_over(game, action)
    seat = game_access.seat_for_uid(game_id, uid)
    controlling = seat is not None and player_control.may_decide_for(game, seat, req.player)
    actor = seat if controlling else req.player
    records.require_current_board(
        game_id, action, req.expected_seq, player=actor, reasoning=req.reasoning
    )
    if seat is not None and not controlling:
        return actor, f"{seat} is not making {req.player}'s decisions"
    return actor, ""


def _refused(game_id: str, action: str, player: str, reason: str) -> dict[str, Any]:
    seq = audit.record(game_id, action, player=player, allowed=False, reason=reason)
    return {"allowed": False, "reason": reason, "log_seq": seq}


@router.post("/undo", response_model=ActionOutcome, response_model_exclude_unset=True)
def action_undo(game_id: str, req: UndoRequest, uid: str | None = None) -> dict[str, Any]:
    """Take back a mana ability whose mana is unspent: the newest one of
    `card_id`, or the newest of all."""
    actor, barred = _gate(game_id, "undo", req, uid)
    records.require_reasoning(game_id, actor, req.reasoning)
    records.require_plan(game_id, actor)
    if barred:
        return _refused(game_id, "undo", req.player, barred)
    with seat_runs.driver.lock(game_id), store.locked(game_id) as game:
        if store.paused_command(game_id) is not None:
            found: Any = "a question is waiting to be answered"
        else:
            found = undo.take_back(game_id, game, req.player, req.card_id)
        if not isinstance(found, str):
            without, step, rest = found
            records.note_action_board(game_id, game)
            seq = store.replace(game_id, without)
            undo.taken_back(game_id, rest)
            revision.bump(game_id)
    if isinstance(found, str):
        return _refused(game_id, "undo", req.player, found)
    card = engine_api.find_card(without, UUID(step.source))
    audit.record(
        game_id,
        "undo",
        reasoning=req.reasoning,
        _fill_seq=seq,
        player=req.player,
        allowed=True,
        card_id=step.source,
        card=card.card.name,
        takes_back=list(step.seqs),
    )
    return {"allowed": True, "log_seq": seq}


@router.post("/cancel-cast", response_model=ActionOutcome, response_model_exclude_unset=True)
def action_cancel_cast(
    game_id: str, req: CancelCastRequest, uid: str | None = None
) -> dict[str, Any]:
    """Drop a cast or an activation that is waiting for a question before it is
    finished. The committed game was never touched by it."""
    actor, barred = _gate(game_id, "cancel_cast", req, uid)
    records.require_reasoning(game_id, actor, req.reasoning)
    records.require_plan(game_id, actor)
    if barred:
        return _refused(game_id, "cancel_cast", req.player, barred)
    with seat_runs.driver.lock(game_id), store.locked(game_id) as game:
        paused = store.paused_command(game_id)
        reason = undo.cancel_refusal(game, paused, req.player)
        if reason is None:
            action = "activate" if paused[0].kind == "activate_ability" else "cast"
            takes_back = audit.paused_rows(game_id, action, req.player, len(paused[1]))
            store.clear_paused_command(game_id)
            seat_runs.driver.drop_keep_next(game_id, player_control.decider(game, req.player))
    if reason is not None:
        return _refused(game_id, "cancel_cast", req.player, reason)
    seq = audit.record(
        game_id,
        "cancel_cast",
        reasoning=req.reasoning,
        player=req.player,
        allowed=True,
        takes_back=takes_back,
    )
    return {"allowed": True, "log_seq": seq}
