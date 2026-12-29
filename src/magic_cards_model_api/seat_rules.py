"""When a seat's passing run stops, ported from `ui/priority.js`. Pure functions of the board.

A `state` is the part of the board view the rules read: `you`, `priority_holder`,
`active_player`, `turn_number`, `turns_taken`, `step`, `first_strike_damage_step`, `stack`,
`pending_decision`, `combat`, `battlefield`, `players`, `winner`, `drawn`.
"""

from __future__ import annotations

from typing import Any

from .seatkit import decides_for, decision_is_mine, holds_priority
from .serialize import FIRST_STRIKE_DAMAGE

#: Untap and cleanup give nobody priority (CR 502.4, 514.3), so neither can be a stop.
STOP_STEPS = (
    "upkeep",
    "draw",
    "precombat_main",
    "beginning_of_combat",
    "declare_attackers",
    "declare_blockers",
    FIRST_STRIKE_DAMAGE,
    "combat_damage",
    "end_of_combat",
    "postcombat_main",
    "end_step",
)

_ORDER = ("untap", *STOP_STEPS, "cleanup")

_BOOLEANS = {
    "on_stack": ("onStack", True),
    "at_own_attack": ("askAttackers", True),
    "ask_blockers": ("askBlockers", True),
    "auto_pass_nothing": ("autoPassNothing", True),
    "skip_idle_stops": ("skipIdleStops", False),
    "auto_forced": ("autoForced", True),
}

DEFAULT_MINE = ("precombat_main", "declare_attackers", "postcombat_main")
DEFAULT_THEIRS = ("declare_attackers", "end_step")


def settings_from_account(preferences: dict[str, Any]) -> dict[str, Any]:
    """The `seat_runs` columns a new game starts with, from the account's stored
    preferences: `passing` (the shape `GET .../passing` sends as `settings`), else the
    old UI's `stops`, else the defaults. An absent tick reads as its default."""
    new = preferences.get("passing")
    if isinstance(new, dict):
        return columns_from_settings(new)
    old = preferences.get("stops")
    old = old if isinstance(old, dict) else {"mine": DEFAULT_MINE, "theirs": DEFAULT_THEIRS}
    stops: dict[str, Any] = {
        side: [s for s in old.get(side) or () if s in STOP_STEPS] for side in ("mine", "theirs")
    }
    for key, (old_key, default) in _BOOLEANS.items():
        # only a tick the new page has a switch for: another could never be set back
        switched = key in ("on_stack", "at_own_attack")
        stops[key] = bool(old.get(old_key, default)) if switched else default
    yields = old.get("yieldTo")
    return {
        "stops": stops,
        "keep_priority": old.get("keepPriorityByDefault") is not False,
        "order_identical_triggers": False,
        "yields": [
            {k: y.get(k) for k in ("controller", "name", "text")}
            for y in (yields if isinstance(yields, list) else [])
            if isinstance(y, dict)
        ],
        "auto_answers": [],
    }


def columns_from_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """`settings` (wire shape, any part of it) over the defaults, as columns."""
    columns = settings_from_account({})
    return apply_settings(columns, settings)


def apply_settings(columns: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    stops = dict(columns["stops"])
    sides = settings.get("stops")
    if isinstance(sides, dict):
        stops["mine"] = [s for s in STOP_STEPS if sides.get(s) in ("mine", "both")]
        stops["theirs"] = [s for s in STOP_STEPS if sides.get(s) in ("theirs", "both")]
    for key in _BOOLEANS:
        if isinstance(settings.get(key), bool):
            stops[key] = settings[key]
    result = {**columns, "stops": stops}
    for key in ("keep_priority", "order_identical_triggers", "yields", "auto_answers"):
        if settings.get(key) is not None:
            result[key] = settings[key]
    return result


def settings_view(columns: dict[str, Any]) -> dict[str, Any]:
    stops = columns["stops"]
    sides = {}
    for step in STOP_STEPS:
        mine, theirs = step in stops["mine"], step in stops["theirs"]
        if mine or theirs:
            sides[step] = "both" if mine and theirs else "mine" if mine else "theirs"
    return {
        "stops": sides,
        **{key: stops.get(key, default) for key, (_, default) in _BOOLEANS.items()},
        **{
            key: columns[key]
            for key in ("keep_priority", "order_identical_triggers", "yields", "auto_answers")
        },
    }


def position(state: dict[str, Any]) -> str | None:
    """The two combat damage steps of CR 510.4 are two positions."""
    return FIRST_STRIKE_DAMAGE if state.get("first_strike_damage_step") else state.get("step")


def turn_of(state: dict[str, Any]) -> list[Any]:
    """Which turn this is: `turn_number` counts rounds, not turns."""
    return [state.get("turn_number"), state.get("turns_taken"), state.get("active_player")]


def origin(state: dict[str, Any]) -> dict[str, Any]:
    return {"turn": turn_of(state), "step": position(state), "left": False}


def mark_left(mark: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Once the board has left the occurrence `mark` was set in, its next one counts."""
    if mark["turn"] == turn_of(state) and mark["step"] == position(state):
        return mark
    return {**mark, "left": True}


def _at_origin(mark: dict[str, Any], state: dict[str, Any]) -> bool:
    return not mark["left"] and mark_left(mark, state) is mark


def is_yielded(obj: dict[str, Any], yields: list[dict[str, Any]]) -> bool:
    return any(all(y.get(k) == obj.get(k) for k in ("controller", "name", "text")) for y in yields)


_NOT_A_MOVE = frozenset({"pass_priority", "concede", "activate_mana"})


def only_pass_legal(rows: Any) -> bool:
    """Whether the legal-actions `rows` leave nothing but passing. A row not understood
    counts as a move."""
    if not isinstance(rows, list):
        return False
    return all(
        isinstance(row, dict) and (row.get("kind") in _NOT_A_MOVE or row.get("affordable") == "no")
        for row in rows
    )


def idle_window(state: dict[str, Any], seen: set[str], *, own_main_too: bool = False) -> bool:
    """Whether this is a board the server may pass with no run: never in this seat's own
    main phase with an empty stack, never over an object of its own that is new."""
    if state.get("winner") or state.get("drawn") or state.get("pending_decision"):
        return False
    me = state["you"]
    if not holds_priority(state, me):
        return False
    stack = state.get("stack") or []
    own = decides_for(state, me)
    main = state.get("step") in ("precombat_main", "postcombat_main")
    if not own_main_too and state.get("active_player") in own and main and not stack:
        return False
    return not any(obj["id"] not in seen and obj.get("controller") in own for obj in stack)


def attacked_now(state: dict[str, Any]) -> bool:
    if state.get("step") != "declare_blockers":
        return False
    attacks = (state.get("combat") or {}).get("attacks") or []
    if not attacks:
        return False
    me = state["you"]
    yours = {c["id"] for c in state.get("battlefield") or () if c.get("controller") == me}
    if any(a.get("defender") == me or a.get("defender") in yours for a in attacks):
        return True
    return state.get("active_player") != me


def _missed(stop: dict[str, Any], state: dict[str, Any]) -> bool:
    """Whether this turn went past the stop's step without the board ever being there
    (a skipped draw, no attack and so no blockers, no first striker)."""
    now, target = _ORDER.index(position(state)), _ORDER.index(stop["step"])
    return now > target and (stop["turn"] != turn_of(state) or _ORDER.index(stop["from"]) < target)


def stop_message(stop: dict[str, Any], state: dict[str, Any]) -> str:
    if "object_id" in stop:
        return "the object you stopped before is about to resolve"
    if stop["step"] != position(state):
        return "that step did not happen"
    return f"stop at {position(state).replace('_', ' ')}"


def auto_answer(
    answers: list[dict[str, Any]], name: str, text: str | None, prompt: str
) -> bool | None:
    """The stored always-yes or always-no for one question of one effect: the card asking,
    the text of the object resolving (`None` for a spell, and with nothing on the stack)
    and the question's own prompt."""
    for answer in answers:
        if (answer["name"], answer.get("text"), answer.get("prompt")) == (name, text, prompt):
            return answer["answer"]
    return None


def drop_missed(
    one_time: list[dict[str, Any]], state: dict[str, Any], goal: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """A step the turn went past ends only the run that asked for it (`goal["target"]`);
    left over from an earlier run, its stop is dropped."""
    side = "mine" if state.get("active_player") == state["you"] else "theirs"
    target = goal.get("target") if goal else None
    return [
        stop
        for stop in one_time
        if "object_id" in stop
        or stop["step"] == target
        or stop["side"] not in ("both", side)
        or not _missed(stop, state)
    ]


def fired_stop(state: dict[str, Any], one_time: list[dict[str, Any]]) -> int | None:
    """The index of the one-time stop this board reaches, or has gone past."""
    stack = state.get("stack") or []
    mine = state.get("active_player") == state["you"]
    for index, stop in enumerate(one_time):
        if "object_id" in stop:
            if stack and stack[0]["id"] == stop["object_id"]:
                return index
        elif stop["side"] in ("both", "mine" if mine else "theirs") and (
            (stop["step"] == position(state) and not _at_origin(stop, state))
            or _missed(stop, state)
        ):
            return index
    return None


def _reached(state: dict[str, Any], goal: dict[str, Any]) -> str | None:
    until, new_turn = goal["until"], goal["turn"] != turn_of(state)
    if until == "stack_empty" and not state.get("stack"):
        return "the stack is empty"
    if new_turn and (until == "end_of_turn" or (until == "something" and goal.get("this_turn"))):
        return "the turn has ended"
    if until == "end_of_turn" and position(state) == "end_step" and not _at_origin(goal, state):
        mine = state.get("active_player") == state["you"]
        return f"stop at {'your' if mine else 'their'} end step"
    if until == "my_turn" and new_turn and state.get("active_player") == state["you"]:
        return "your turn"
    return None


#: Steps every turn has; the blocks and damage come only with an attack.
_SURE_STEPS = frozenset(STOP_STEPS) - {"declare_blockers", FIRST_STRIKE_DAMAGE, "combat_damage"}


def own_new_turn(state: dict[str, Any], goal: dict[str, Any]) -> bool:
    """Whether a run "until something happens" has reached the seat's next turn."""
    return (
        goal["until"] == "something"
        and goal["turn"] != turn_of(state)
        and state.get("active_player") == state["you"]
    )


def _nothing_ahead(
    state: dict[str, Any], settings: dict[str, Any], one_time: list[dict[str, Any]]
) -> bool:
    """Whether this turn of the seat has no stop of its own that is sure to come."""
    once = {s.get("step") for s in one_time if s.get("side") in ("mine", "both")}
    return not _SURE_STEPS & (set(settings["stops"]["mine"]) | once)


def stop_reason(
    state: dict[str, Any],
    goal: dict[str, Any],
    settings: dict[str, Any],
    one_time: list[dict[str, Any]],
) -> str | None:
    """Why the run `goal` must end on this board, or `None`. `settings` is the
    `seat_runs` columns. Ticked stops count for `until: something` without `this_turn`
    only (Magic Online's key 2 runs past them, as the destinations do); one-time stops
    count for all.

    A decision addressed to somebody else is not a stop (the owner's ruling); the caller
    does not pass while one stands."""
    if state.get("winner") or state.get("drawn"):
        return "the game is over"
    pending = state.get("pending_decision")
    if pending:
        mine = decision_is_mine(pending, state, state["you"])
        return "a decision is pending" if mine else None
    if attacked_now(state) and not _at_origin(goal, state):
        return "you are being attacked"
    stops = settings["stops"]
    if stops.get("on_stack", True) and any(
        obj["id"] not in goal["known"] and not is_yielded(obj, settings["yields"])
        for obj in state.get("stack") or ()
    ):
        return "something new is on the stack"
    fired = fired_stop(state, one_time)
    if fired is not None:
        return stop_message(one_time[fired], state)
    reached = _reached(state, goal)
    if reached is not None:
        return reached
    # a run never plays a whole turn of the seat away
    if own_new_turn(state, goal) and _nothing_ahead(state, settings, one_time):
        return "your turn"
    mine = state.get("active_player") == state["you"]
    side = stops["mine" if mine else "theirs"]
    ticked = goal["until"] == "something" and not goal.get("this_turn")
    if ticked and position(state) in side and not _at_origin(goal, state):
        return f"stop at {'your' if mine else 'their'} {position(state).replace('_', ' ')}"
    return None
