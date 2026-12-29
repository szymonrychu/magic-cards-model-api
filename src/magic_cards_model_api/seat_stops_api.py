"""The steps one seat has ticked, read and set by its own `uid`: how an agent
reaches its stops. The player's page uses `seat_runs_api`; nothing here starts
the server's passing."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from . import game_access, seat_rules, seat_runs, seat_runs_api
from .schemas import RequestModel
from .store import store

router = APIRouter(
    prefix="/api/games/{game_id}/stops",
    tags=["passing"],
    route_class=game_access.GameAccessRoute,
)


class SeatStops(BaseModel):
    stops: dict[str, str]


class SeatStopsUpdate(RequestModel):
    stops: dict[seat_runs_api.Step, seat_runs_api.Side]
    """Replaces every step stop; a step left out is off."""


def _columns(game_id: str, player: str) -> dict[str, Any]:
    row = store.get_seat_run(game_id, player)
    if row is not None:
        return seat_runs.columns_of(row)
    # An agent's seat starts as a new player does, never as the game owner's account.
    if player in store.ai_players(game_id):
        return seat_rules.settings_from_account({})
    return seat_runs_api._from_account(game_id)


def _view(columns: dict[str, Any]) -> dict[str, Any]:
    return {"stops": seat_rules.settings_view(columns)["stops"]}


@router.get("", response_model=SeatStops)
def get_stops(game_id: str, uid: str | None = None) -> dict[str, Any]:
    return _view(_columns(game_id, seat_runs_api._seat(game_id, uid)))


@router.put("", response_model=SeatStops)
def put_stops(game_id: str, req: SeatStopsUpdate, uid: str | None = None) -> dict[str, Any]:
    player = seat_runs_api._seat(game_id, uid)
    with seat_runs.driver.lock(game_id):
        columns = seat_rules.apply_settings(_columns(game_id, player), {"stops": req.stops})
        store.update_seat_run(game_id, player, **columns)
    return _view(columns)
