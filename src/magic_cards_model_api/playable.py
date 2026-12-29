"""What a seat can play right now, kept off the board read because it costs more."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Request, Response

from . import audit, player_control, revision, visibility
from .action_rows import legal_action_rows
from .board_scope import read_on_one_board
from .schemas import PlayableResponse
from .store import store

router = APIRouter(prefix="/api", tags=["playable"])

_LIMIT = 256
_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
_locks: dict[tuple[str, str], threading.Lock] = {}


def _compute(game_id: str, game: Any, player: str) -> dict[str, list[str]]:
    holder = game.priority.holder if game.priority is not None else None
    if (
        holder is None
        or game.is_over
        or store.paused_command(game_id) is not None
        or player_control.decider(game, holder) != player
    ):
        return {}
    _, rows = read_on_one_board(lambda: legal_action_rows(game, holder, None), game)
    found: dict[str, list[str]] = {}
    for row in rows:
        card_id = row.get("card_id")
        if card_id is None or row.get("affordable") == "no":
            continue
        kinds = found.setdefault(card_id, [])
        if row["kind"] not in kinds:
            kinds.append(row["kind"])
    return found


@router.get("/games/{game_id}/playable", response_model=PlayableResponse)
def get_playable(
    game_id: str, player: str, request: Request, response: Response, uid: str | None = None
) -> Any:
    """Per card id, what `player` can do with it now, computed once per board
    number. Empty while they may not act. `uid` as for `legal-actions`."""
    # The tag before the board: a command between the two must not leave old
    # rows under the new tag (`revision.etag`).
    tag = revision.etag(store, game_id, player, {"playable"})
    last_seq = audit.last_seq(game_id)
    game = store.get(game_id)
    if game is None:
        raise KeyError(f"no game {game_id}")
    viewer = visibility.resolve_viewer(game_id, uid)
    if (
        viewer is not visibility.ADMIN
        and viewer != player
        and not (isinstance(viewer, str) and player_control.may_decide_for(game, viewer, player))
    ):
        raise ValueError(f"that uid does not open {player}'s seat")
    headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    key = (game_id, player)
    with _locks.setdefault(key, threading.Lock()):
        held = _cache.get(key)
        if held is None or held[0] != tag:
            if len(_cache) >= _LIMIT:
                _cache.clear()
                _locks.clear()
            body = {"last_seq": last_seq, "playable": _compute(game_id, game, player)}
            held = _cache[key] = (tag, body)
    return held[1]
