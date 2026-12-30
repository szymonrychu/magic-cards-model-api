"""The rules of `priority.js` (`tests/test_ui_priority.py`, `test_ui_autopilot*.py`,
`test_ui_human_speed.py`) as the server runs them (`seat_rules`)."""

from __future__ import annotations

from typing import Any

import pytest

from magic_cards_model_api import seat_rules as rules


def board(**over: Any) -> dict[str, Any]:
    state = {
        "you": "alice",
        "priority_holder": "alice",
        "active_player": "alice",
        "turn_number": 3,
        "turns_taken": 5,
        "step": "precombat_main",
        "first_strike_damage_step": False,
        "stack": [],
        "pending_decision": None,
        "combat": {"attacks": []},
        "battlefield": [],
        "players": [{"username": "alice"}, {"username": "bob"}],
        "winner": None,
        "drawn": None,
    }
    return {**state, **over}


def spell(ident: str, controller: str = "bob") -> dict[str, str]:
    return {"id": ident, "controller": controller, "name": "Bolt", "text": "3 damage"}


def settings(mine=(), theirs=(), **stops: Any) -> dict[str, Any]:
    columns = rules.settings_from_account({})
    columns["stops"].update(mine=list(mine), theirs=list(theirs), **stops)
    return columns


def goal(start: dict[str, Any], until: str = "something") -> dict[str, Any]:
    known = [obj["id"] for obj in start["stack"]]
    return {**rules.origin(start), "until": until, "known": known}


def first_stop(start, timeline, columns, until="something"):
    """Run from `start` over `timeline`, as `Driver` does: (index, reason) of the stop."""
    run = goal(start, until)
    for index, state in enumerate(timeline):
        run = rules.mark_left(run, state)
        reason = rules.stop_reason(state, run, columns, [])
        if reason is not None:
            return index, reason
    return None


def test_the_defaults_and_the_old_ui_stops_are_converted() -> None:
    fresh = rules.settings_view(rules.settings_from_account({}))
    assert fresh["stops"] == {
        "precombat_main": "mine",
        "declare_attackers": "both",
        "postcombat_main": "mine",
        "end_step": "theirs",
    }
    assert fresh["keep_priority"] and fresh["on_stack"] and fresh["at_own_attack"]
    assert fresh["auto_pass_nothing"] and fresh["ask_blockers"] and fresh["auto_forced"]
    assert not fresh["skip_idle_stops"]

    old = {
        "mine": ["upkeep"],
        "onStack": False,
        "keepPriorityByDefault": False,
        "askAttackers": False,
        "yieldTo": [{"controller": "bob", "name": "Bolt", "text": "t", "x": 1}],
    }
    converted = rules.settings_view(rules.settings_from_account({"stops": old}))
    assert converted["stops"] == {"upkeep": "mine"}
    assert not converted["on_stack"] and not converted["keep_priority"]
    assert not converted["at_own_attack"] and converted["ask_blockers"]
    assert converted["yields"] == [{"controller": "bob", "name": "Bolt", "text": "t"}]


def test_a_game_over_and_a_decision_stop_but_not_the_opponents_decision() -> None:
    start = board()
    assert rules.stop_reason(board(winner="bob"), goal(start), settings(), []) == "the game is over"
    mine = board(pending_decision={"player": "alice", "kind": "may"})
    theirs = board(step="draw", pending_decision={"player": "bob", "kind": "may"})
    assert rules.stop_reason(mine, goal(start), settings(), []) == "a decision is pending"
    assert rules.stop_reason(theirs, goal(start), settings(mine=["draw"]), []) is None


def test_something_new_on_the_stack_stops_unless_unticked_or_yielded() -> None:
    state = board(stack=[spell("a")])
    start = goal(board())
    assert "stack" in rules.stop_reason(state, start, settings(), [])
    assert rules.stop_reason(state, start, settings(on_stack=False), []) is None
    yielding = settings()
    yielding["yields"] = [{"controller": "bob", "name": "Bolt", "text": "3 damage"}]
    assert rules.stop_reason(state, start, yielding, []) is None
    assert rules.stop_reason(state, goal(state), settings(), []) is None


def test_being_attacked_stops_except_in_the_step_the_run_began_in() -> None:
    attacked = board(
        step="declare_blockers",
        active_player="bob",
        combat={"attacks": [{"defender": "alice"}]},
    )
    assert rules.stop_reason(attacked, goal(board()), settings(), []) == "you are being attacked"
    assert rules.stop_reason(attacked, goal(attacked), settings(), []) is None
    attacking = board(step="declare_blockers", combat={"attacks": [{"defender": "bob"}]})
    assert rules.stop_reason(attacking, goal(board()), settings(), []) is None


def test_a_ticked_stop_is_per_side_and_means_its_next_occurrence() -> None:
    columns = settings(mine=["draw"], theirs=["upkeep"])
    timeline = [
        board(step="draw"),
        board(step="draw", active_player="bob", turns_taken=6),
        board(step="upkeep", turn_number=4, turns_taken=7),
        board(step="draw", turn_number=4, turns_taken=7),
    ]
    assert first_stop(board(step="draw"), timeline, columns) == (3, "stop at your draw")
    theirs = [board(step="upkeep", active_player="bob")]
    assert first_stop(board(step="draw"), theirs, columns) == (0, "stop at their upkeep")


def test_the_first_strike_damage_step_is_a_position_of_its_own() -> None:
    first = board(step="combat_damage", first_strike_damage_step=True)
    regular = board(step="combat_damage")
    columns = settings(mine=["combat_damage"])
    assert rules.position(first) == "first_strike_damage"
    assert first_stop(first, [first, regular], columns) == (1, "stop at your combat damage")


@pytest.mark.parametrize(
    ("until", "index"), [("stack_empty", 0), ("end_of_turn", 1), ("my_turn", 3)]
)
def test_the_destinations_run_past_the_ticked_stops(until: str, index: int) -> None:
    timeline = [
        board(step="postcombat_main"),
        board(step="end_step"),
        board(step="upkeep", active_player="bob", turns_taken=6),
        board(step="upkeep", turn_number=4, turns_taken=7),
    ]
    columns = settings(mine=["postcombat_main", "end_step"])
    assert first_stop(board(), timeline, columns, until)[0] == index


def test_a_one_time_stop_fires_on_its_side_and_not_where_it_was_set() -> None:
    here = {**rules.origin(board(step="end_step")), "side": "theirs"}
    theirs = board(step="end_step", active_player="bob", turns_taken=6)
    assert rules.fired_stop(board(step="end_step"), [here]) is None
    assert rules.fired_stop(theirs, [here]) == 0
    before = {"object_id": "a"}
    assert rules.fired_stop(board(stack=[spell("b"), spell("a")]), [before]) is None
    assert rules.fired_stop(board(stack=[spell("a")]), [before]) == 0


def test_only_pass_legal() -> None:
    idle = [
        {"kind": "pass_priority"},
        {"kind": "activate_mana"},
        {"kind": "cast", "affordable": "no"},
    ]
    assert rules.only_pass_legal(idle)
    assert not rules.only_pass_legal([{"kind": "cast", "affordable": "unknown"}])
    assert not rules.only_pass_legal([{"kind": "play_land"}])
    assert not rules.only_pass_legal(["?"])
    assert not rules.only_pass_legal(None)


def test_the_idle_window() -> None:
    assert rules.idle_window(board(step="upkeep"), set())
    assert not rules.idle_window(board(), set())
    assert rules.idle_window(board(), set(), own_main_too=True)
    assert not rules.idle_window(board(priority_holder="bob"), set())
    own = board(step="upkeep", stack=[spell("a", "alice")])
    assert not rules.idle_window(own, set())
    assert rules.idle_window(own, {"a"})
    assert rules.idle_window(board(stack=[spell("a")]), set())


@pytest.mark.parametrize(
    ("set_at", "now", "missed"),
    [
        ("upkeep", board(step="precombat_main"), True),
        ("end_step", board(step="end_step", turns_taken=5), False),
        ("postcombat_main", board(step="end_step"), False),
        ("end_step", board(step="precombat_main", turn_number=4, turns_taken=7), True),
        ("upkeep", board(step="precombat_main", active_player="bob", turns_taken=6), False),
    ],
)
def test_a_step_stop_whose_step_did_not_happen_is_reached(set_at, now, missed) -> None:
    stop = {**rules.origin(board(step=set_at)), "from": set_at, "step": "draw", "side": "mine"}
    stop["left"] = True
    assert (rules.fired_stop(now, [stop]) == 0) is missed
    if missed:
        assert rules.stop_message(stop, now) == "that step did not happen"


def test_key_2_runs_past_ticked_stops_and_plain_until_something_does_not() -> None:
    columns = settings(mine=["declare_attackers"])
    state = board(step="declare_attackers")
    plain = goal(board())
    assert rules.stop_reason(state, plain, columns, []) == "stop at your declare attackers"
    assert rules.stop_reason(state, {**plain, "this_turn": True}, columns, []) is None
    stop = {"object_id": "a"}
    stacked = board(stack=[spell("a")])
    this_turn = {**goal(stacked), "this_turn": True}
    assert rules.stop_reason(stacked, this_turn, columns, [stop]) is not None


def test_an_automatic_answer_is_for_one_question_of_one_effect() -> None:
    answers = [{"name": "Charm", "text": "t", "prompt": "draw a card?", "answer": True}]
    assert rules.auto_answer(answers, "Charm", "t", "draw a card?") is True
    assert rules.auto_answer(answers, "Charm", "t", "lose 2 life?") is None
    assert rules.auto_answer(answers, "Charm", "other", "draw a card?") is None
    assert rules.auto_answer(answers, "Other", "t", "draw a card?") is None


def test_yield_turn_passes_what_is_cast_and_still_stops_for_the_rest() -> None:
    start = board(active_player="bob", step="upkeep")
    cast = board(active_player="bob", step="draw", stack=[spell("s1")])
    columns = settings(theirs=["end_step"])
    later = board(active_player="bob", step="end_step")
    mine = board(turns_taken=6, step="upkeep")
    stopped = first_stop(start, [cast, later, mine], columns, "yield_turn")
    assert stopped == (2, "the turn has ended")

    attack = board(
        active_player="bob",
        step="declare_blockers",
        combat={"attacks": [{"defender": "alice"}]},
    )
    assert first_stop(start, [cast, attack], columns, "yield_turn") == (1, "you are being attacked")
    asked = board(active_player="bob", pending_decision={"player": "alice", "kind": "may"})
    assert first_stop(start, [cast, asked], columns, "yield_turn") == (1, "a decision is pending")
