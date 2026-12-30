"""Passing on the server, over HTTP. Every route answers for the seat its `uid` opens and
no other: there is no way to read the other seat's stops or run."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import game_access, records, seat_rules, seat_runs
from .schemas import RequestModel
from .store import store

router = APIRouter(
    prefix="/api/games/{game_id}/passing",
    tags=["passing"],
    route_class=game_access.GameAccessRoute,
)

Side = Literal["mine", "theirs", "both"]
Step = Literal[
    "upkeep",
    "draw",
    "precombat_main",
    "beginning_of_combat",
    "declare_attackers",
    "declare_blockers",
    "first_strike_damage",
    "combat_damage",
    "end_of_combat",
    "postcombat_main",
    "end_step",
]


class Yield(RequestModel):
    """A stack object by the fields the board view sends for it."""

    controller: str
    name: str
    text: str | None = None
    """Spells on the stack have no `text`."""


class AutoAnswer(RequestModel):
    name: str
    """The card asking a yes-or-no question."""
    text: str | None = None
    """The `text` of the stack object resolving; spells have none."""
    prompt: str
    """The question's `prompt`."""
    answer: bool


class PassingUpdate(RequestModel):
    """Only what is sent changes; a list replaces the stored one."""

    stops: dict[Step, Side] | None = None
    """Replaces every step stop; a step left out is off."""
    on_stack: bool | None = None
    at_own_attack: bool | None = None
    ask_blockers: bool | None = None
    auto_pass_nothing: bool | None = None
    skip_idle_stops: bool | None = None
    auto_forced: bool | None = None
    keep_priority: bool | None = None
    order_identical_triggers: bool | None = None
    yields: list[Yield] | None = None
    auto_answers: list[AutoAnswer] | None = None
    keep_next: bool | None = None
    """Keep priority, or not, for the next cast or activation only."""
    stop_before: str | None = None
    """A stack object id: stop, once, when it is about to resolve."""
    stop_before_on: bool = True
    """With `stop_before`: put that stop on, or take it off."""


class RunRequest(RequestModel):
    until: Literal["something", "end_of_turn", "my_turn", "stack_empty", "step", "yield_turn"]
    """`yield_turn`: the rest of this turn, also past what is new on the stack."""
    this_turn: bool = False
    """With `something`: end with the turn too."""
    step: Step | None = None
    side: Side = "both"
    expected_seq: int | None = None
    """The board the run was asked on; refused (409) when the game has moved."""


class PassingSettings(BaseModel):
    stops: dict[str, str]
    on_stack: bool
    at_own_attack: bool
    ask_blockers: bool
    auto_pass_nothing: bool
    skip_idle_stops: bool
    auto_forced: bool
    keep_priority: bool
    order_identical_triggers: bool
    yields: list[dict[str, str | None]]
    auto_answers: list[dict[str, Any]]


class PassingRun(BaseModel):
    until: str
    passes: int


class OneTimeStop(BaseModel):
    step: str | None = None
    side: str | None = None
    object_id: str | None = None


class PassingView(BaseModel):
    active: bool
    """Whether the server passes for this seat."""
    server_answers: bool
    """True while a run is on: the server gives the automatic answers (empty attack or
    blocks, forced decisions) and the page must not."""
    settings: PassingSettings
    run: PassingRun | None
    one_time_stops: list[OneTimeStop]
    stopped_because: str | None
    seq: int
    """The board number, for `expected_seq` on a pass of your own."""


def _seat(game_id: str, uid: str | None) -> str:
    player = game_access.seat_for_uid(game_id, uid)
    if player is None or store.get(game_id) is None:
        raise KeyError(f"no game {game_id}")
    return player


def _from_account(game_id: str) -> dict[str, Any]:
    owner = store.owner_user_id(game_id)
    stored = store.get_user_preferences(owner) if owner else None
    return seat_rules.settings_from_account((stored or {}).get("preferences") or {})


def _view(game_id: str, player: str) -> dict[str, Any]:
    row = store.get_seat_run(game_id, player)
    columns = seat_runs.columns_of(row) if row is not None else _from_account(game_id)
    run = (row.run if row is not None else None) or None
    goal = run["goal"] if run else None
    return {
        "active": run is not None,
        "server_answers": goal is not None,
        "settings": seat_rules.settings_view(columns),
        "run": {"until": goal["until"], "passes": goal["passes"]} if goal else None,
        "one_time_stops": row.one_time_stops if row is not None else [],
        "stopped_because": run["stopped_because"] if run else None,
        "seq": store.max_record_seq(game_id),
    }


def _refuse_ai(game_id: str, player: str) -> None:
    if player in store.ai_players(game_id):
        raise HTTPException(status_code=422, detail="an AI seat passes for itself")


def _open(game_id: str, player: str) -> tuple[dict[str, Any], dict[str, Any], list[Any]]:
    """The seat's columns, passing state and one-time stops, created from the account."""
    _refuse_ai(game_id, player)
    game = store.get(game_id)
    if game.is_over:
        raise HTTPException(status_code=409, detail="the game is over")
    row = store.get_seat_run(game_id, player)
    if row is None:
        return _from_account(game_id), seat_runs.fresh_state(), []
    return seat_runs.columns_of(row), row.run or seat_runs.fresh_state(), row.one_time_stops


def _save(
    game_id: str, player: str, columns: dict[str, Any], run: dict[str, Any], one_time: list[Any]
) -> dict[str, Any]:
    store.update_seat_run(game_id, player, **{**columns, "run": run, "one_time_stops": one_time})
    seat_runs.driver.watch(game_id, player)
    return _view(game_id, player)


@router.get("", response_model=PassingView)
def get_passing(game_id: str, uid: str | None = None) -> dict[str, Any]:
    player = _seat(game_id, uid)
    _refuse_ai(game_id, player)
    return _view(game_id, player)


@router.put("", response_model=PassingView)
def put_passing(game_id: str, req: PassingUpdate, uid: str | None = None) -> dict[str, Any]:
    """Change the seat's settings, and put it on the server's passing."""
    player = _seat(game_id, uid)
    with seat_runs.driver.lock(game_id):
        columns, run, one_time = _open(game_id, player)
        sent = req.model_dump(exclude_none=True)
        old_yields = columns["yields"]
        if sent.keys() & {"auto_answers", "order_identical_triggers"}:
            seat_runs.driver.retry((game_id, player))
        columns = seat_rules.apply_settings(columns, sent)
        if "keep_next" in sent:
            run = {**run, "keep_next": sent["keep_next"]}
        if "stop_before" in sent:
            one_time = [s for s in one_time if s.get("object_id") != sent["stop_before"]]
            if sent["stop_before_on"]:
                one_time.append({"object_id": sent["stop_before"]})
        stack = (
            seat_runs.light_view(store.get(game_id), game_id, player)["stack"]
            if "yields" in sent
            else []
        )
        # "Always yield to this" passes it now, also where a stop left it.
        if (
            stack
            and seat_rules.is_yielded(stack[0], columns["yields"])
            and not seat_rules.is_yielded(stack[0], old_yields)
        ):
            run = {**run, "held": None}
            seat_runs.driver.rejudge((game_id, player))
        return _save(game_id, player, columns, run, one_time)


@router.post("/run", response_model=PassingView)
def start_run(game_id: str, req: RunRequest, uid: str | None = None) -> dict[str, Any]:
    player = _seat(game_id, uid)
    if req.until == "step" and req.step is None:
        raise HTTPException(status_code=422, detail="until 'step' needs a step")
    with seat_runs.driver.lock(game_id):
        columns, run, one_time = _open(game_id, player)
        # A run takes the stack as it is for known, so never one the seat has not seen.
        records.require_current_board(
            game_id, "pass_priority", req.expected_seq, player=player, dry_run=True
        )
        state = seat_runs.light_view(store.get(game_id), game_id, player)
        goal = {
            **seat_rules.origin(state),
            "until": req.until,
            "this_turn": req.this_turn,
            "known": [obj["id"] for obj in state["stack"]],
            "passes": 0,
            "target": req.step if req.until == "step" else None,
        }
        if req.until == "step":
            mark = seat_rules.origin(state)
            stop = {**mark, "from": mark["step"], "step": req.step, "side": req.side}
            one_time = [s for s in one_time if s.get("step") != req.step] + [stop]
            # A step stop's `step` is where it fires, not where it was set.
            stop["left"] = seat_rules.position(state) != req.step
        run = {**run, "goal": goal, "held": None, "stopped_because": None}
        return _save(game_id, player, columns, run, one_time)


@router.delete("/run", response_model=PassingView)
def stop_run(game_id: str, uid: str | None = None) -> dict[str, Any]:
    """Stop: end the run, drop one-time stops and a pass still owed."""
    player = _seat(game_id, uid)
    with seat_runs.driver.lock(game_id):
        columns, run, _ = _open(game_id, player)
        state = seat_runs.light_view(store.get(game_id), game_id, player)
        run = {**run, "goal": None, "owed": [], "keep_next": None}
        run["held"] = seat_runs.signature_of(state)
        return _save(game_id, player, columns, {**run, "stopped_because": None}, [])
