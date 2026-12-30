"""Human-side speed, quality-neutral: every auto-action here is an opt-out
tick in the stops settings (absent reads as ticked).

The pure logic lives in `web/src/logic/js/priority.js`, driven as the real
module under Node."""

from __future__ import annotations

from ui_node import requires_node, run_module

pytestmark = requires_node


# ---------------------------------------------------------------- stops keys


def test_speed_stops_default_on_and_yield_list_empty() -> None:
    d = run_module("priority.js", "m.DEFAULT_STOPS")
    assert d["autoForced"] is True
    assert d["autoPassNothing"] is True
    assert d["tappedToast"] is True
    assert d["yieldTo"] == []


def test_speed_stops_absent_reads_as_ticked() -> None:
    result = run_module(
        "priority.js",
        "m.loadStops({ getItem: (k) => k === 'mcm.stops.v2' ? raw : null })",
        raw='{"mine": ["upkeep"], "theirs": [], "onStack": true}',
    )
    assert result["autoForced"] is True
    assert result["autoPassNothing"] is True
    assert result["tappedToast"] is True
    assert result["yieldTo"] == []


def test_speed_stops_unticked_and_yield_list_read_back() -> None:
    result = run_module(
        "priority.js",
        "m.loadStops({ getItem: (k) => k === 'mcm.stops.v2' ? raw : null })",
        raw=(
            '{"mine": [], "theirs": [], "autoForced": false, "autoPassNothing": false,'
            ' "tappedToast": false, "yieldTo": [{"controller": "bob", "name": "X", "text": "t"}]}'
        ),
    )
    assert result["autoForced"] is False
    assert result["autoPassNothing"] is False
    assert result["tappedToast"] is False
    assert result["yieldTo"] == [{"controller": "bob", "name": "X", "text": "t"}]


def test_a_malformed_yield_list_reads_as_empty() -> None:
    result = run_module(
        "priority.js",
        "m.normalizeStops(JSON.parse(raw), true)",
        raw='{"mine": [], "theirs": [], "yieldTo": "nope"}',
    )
    assert result["yieldTo"] == []


def test_remote_stops_merge_over_local_with_absent_as_default() -> None:
    result = run_module(
        "priority.js",
        "m.mergeStops(local, remote)",
        local={"mine": ["upkeep"], "theirs": [], "onStack": False, "autoPassNothing": False},
        remote={"mine": ["draw"], "tappedToast": False},
    )
    assert result["mine"] == ["draw"]
    assert result["theirs"] == []
    assert result["tappedToast"] is False
    # absent in the remote payload reads as the default, not as local's value
    assert result["autoPassNothing"] is True
    assert result["onStack"] is True


# ---------------------------------------------------------- onlyPassLegal


def test_only_pass_legal_ignores_pass_concede_mana_and_unaffordable() -> None:
    rows = [
        {"kind": "pass_priority"},
        {"kind": "concede"},
        {"kind": "activate_mana"},
        {"kind": "cast", "affordable": "no"},
    ]
    assert run_module("priority.js", "m.onlyPassLegal(rows)", rows=rows) is True


def test_only_pass_legal_counts_unknown_affordability_as_a_move() -> None:
    rows = [{"kind": "pass_priority"}, {"kind": "cast", "affordable": "unknown"}]
    assert run_module("priority.js", "m.onlyPassLegal(rows)", rows=rows) is False


def test_only_pass_legal_counts_any_other_row_as_a_move() -> None:
    for kind in ("play_land", "special_action", "activate", "cast"):
        rows = [{"kind": "pass_priority"}, {"kind": kind}]
        assert run_module("priority.js", "m.onlyPassLegal(rows)", rows=rows) is False, kind


def test_only_pass_legal_is_false_for_a_malformed_row() -> None:
    assert run_module("priority.js", "m.onlyPassLegal(rows)", rows=["x"]) is False


# ---------------------------------------------------------------- yielding

BOB_TRIGGER = {"id": "s1", "controller": "bob", "name": "Ocelot Pride", "text": "At the beginning"}


def test_yield_toggle_adds_then_removes() -> None:
    result = run_module(
        "priority.js",
        "(() => { const a = m.toggleYield({ yieldTo: [] }, o);"
        " const b = m.toggleYield(a, o);"
        " return [a.yieldTo, b.yieldTo, m.isYielded(o, a), m.isYielded(o, b)]; })()",
        o=BOB_TRIGGER,
    )
    assert result == [
        [{"controller": "bob", "name": "Ocelot Pride", "text": "At the beginning"}],
        [],
        True,
        False,
    ]


def test_yield_matches_controller_name_and_text() -> None:
    other = {**BOB_TRIGGER, "controller": "alice"}
    result = run_module(
        "priority.js",
        "m.isYielded(other, { yieldTo: [{ controller: 'bob', name: 'Ocelot Pride',"
        " text: 'At the beginning' }] })",
        other=other,
    )
    assert result is False


def _board(**over):
    state = {
        "you": "alice",
        "priority_holder": "alice",
        "active_player": "bob",
        "turn_number": 3,
        "step": "upkeep",
        "first_strike_damage_step": False,
        "stack": [],
        "pending_decision": None,
        "combat": {"attacks": []},
        "battlefield": [],
        "winner": None,
        "drawn": None,
    }
    state.update(over)
    return state


RUN = {
    "verb": "pass_until",
    "startedTurn": 3,
    "startedStep": "upkeep",
    "startedActive": "bob",
    "knownStackIds": [],
    "passes": 0,
    "stillAtStart": False,
}


def test_a_yielded_arrival_does_not_stop_pass_until() -> None:
    reason = run_module(
        "priority.js",
        "m.stopReason(state, run, stops)",
        state=_board(stack=[BOB_TRIGGER]),
        run=RUN,
        stops={
            "mine": [],
            "theirs": [],
            "onStack": True,
            "yieldTo": [{"controller": "bob", "name": "Ocelot Pride", "text": "At the beginning"}],
        },
    )
    assert reason is None


def test_an_unyielded_arrival_still_stops_pass_until() -> None:
    reason = run_module(
        "priority.js",
        "m.stopReason(state, run, stops)",
        state=_board(stack=[BOB_TRIGGER]),
        run=RUN,
        stops={"mine": [], "theirs": [], "onStack": True, "yieldTo": []},
    )
    assert reason == "something new is on the stack"


# ------------------------------------------------------ autoPassWindow


def test_auto_pass_window_open_on_their_turn_with_their_object() -> None:
    assert (
        run_module("priority.js", "m.autoPassWindow(state, [])", state=_board(stack=[BOB_TRIGGER]))
        is True
    )


def test_auto_pass_window_closed_without_priority_or_with_a_decision() -> None:
    assert (
        run_module(
            "priority.js", "m.autoPassWindow(state, [])", state=_board(priority_holder="bob")
        )
        is False
    )
    pending = {"player": "alice", "kind": "may", "generation": 1}
    assert (
        run_module(
            "priority.js", "m.autoPassWindow(state, [])", state=_board(pending_decision=pending)
        )
        is False
    )
    assert (
        run_module("priority.js", "m.autoPassWindow(state, [])", state=_board(winner="bob"))
        is False
    )


def test_auto_pass_window_closed_in_own_main_with_an_empty_stack() -> None:
    for step in ("precombat_main", "postcombat_main"):
        state = _board(active_player="alice", step=step)
        assert run_module("priority.js", "m.autoPassWindow(state, [])", state=state) is False, step
    # own main with something on the stack is an ordinary response window
    state = _board(active_player="alice", step="precombat_main", stack=[BOB_TRIGGER])
    assert run_module("priority.js", "m.autoPassWindow(state, [])", state=state) is True
    # own upkeep with an empty stack is not a main phase
    state = _board(active_player="alice", step="upkeep")
    assert run_module("priority.js", "m.autoPassWindow(state, [])", state=state) is True


def test_auto_pass_window_closed_over_this_seats_own_new_object() -> None:
    own = {"id": "s2", "controller": "alice", "name": "Bolt", "text": ""}
    state = _board(stack=[own, BOB_TRIGGER])
    assert run_module("priority.js", "m.autoPassWindow(state, ['s1'])", state=state) is False
    # already seen (it was there when this seat last held priority): not new
    assert run_module("priority.js", "m.autoPassWindow(state, ['s1', 's2'])", state=state) is True


# ------------------------------------------------------------- shortcuts


def test_shortcuts_map_f2_to_pass_and_f6_to_pass_until_when_offered() -> None:
    state = _board()
    assert run_module("priority.js", "m.shortcutVerb('F2', state)", state=state) == "pass"
    assert run_module("priority.js", "m.shortcutVerb('F6', state)", state=state) == "pass_until"
    assert run_module("priority.js", "m.shortcutVerb('F3', state)", state=state) is None


def test_shortcuts_need_the_verb_offered() -> None:
    state = _board(priority_holder="bob")
    assert run_module("priority.js", "m.shortcutVerb('F2', state)", state=state) is None
    pending = {"player": "alice", "kind": "may", "generation": 1}
    state = _board(pending_decision=pending)
    assert run_module("priority.js", "m.shortcutVerb('F2', state)", state=state) == "pass"
    assert run_module("priority.js", "m.shortcutVerb('F6', state)", state=state) is None
