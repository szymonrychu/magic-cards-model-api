"""The S1 hint and the S2 arming judge read hypothetical facts the way
`script_tools.listing` does (O7/D2).

A play whose selectors name `enters_any`/`unlocks`/`affordable` and the rest
(`conditions.needs_hypothetical`) can only be judged against the engine's own
facts. Before this, `applicable_hint` and `arming._judge_round` called
`_judged` with none, so `conditions.evaluate` raised `HypotheticalRequired`:
the hint silently dropped every such play (the whole hint, in fact) and the
arming judge raised out of the round. Now:

- the facts are fetched once per judgement, however many plays need them;
- a failed fetch marks only the plays that needed it not applicable, with
  why, and never breaks the answer;
- `armable`, which never evaluates a condition, never fetches them.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from conftest import add_card, force_turn_position
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_mcp_input_required import call_tool
from test_playscript_runtime import (
    PREFERENCE,
    _unlocks_land_script,
    land_script,
    register,
    seat_uid,
    wired,
)

from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.playscripts import arming, script_tools
from magic_cards_model_api.playscripts.runtime import Exit, run_script
from magic_cards_model_api.seatkit import HypotheticalFactsUnavailable, Seat


def counting_facts(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"n": 0}
    real = Seat.hypothetical_facts

    def counting(self: Seat, *, horizon: str | None = None) -> dict[str, Any]:
        calls["n"] += 1
        return real(self, horizon=horizon)

    monkeypatch.setattr(Seat, "hypothetical_facts", counting)
    return calls


def broken_facts(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Seat, *, horizon: str | None = None) -> dict[str, Any]:
        raise HypotheticalFactsUnavailable(404)

    monkeypatch.setattr(Seat, "hypothetical_facts", refuse)


def unlocks_hand(client: TestClient, game: str) -> None:
    add_card(client, game, "Island", "alice", "hand")
    add_card(client, game, "Preordain", "alice", "hand")


def wait(monkeypatch: pytest.MonkeyPatch, game: str, uid: str) -> dict[str, Any]:
    server = build_server(wired(monkeypatch, game))
    result = call_tool(server, "wait_for_priority", {"player_uid": uid})
    return json.loads(result.content[0].text)


# -- the S1 hint --------------------------------------------------------------


def test_the_hint_judges_facts_needing_plays_with_one_fetch(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("drop-unlocks-a", priority=50),
        _unlocks_land_script("drop-unlocks-b", priority=40),
    )
    calls = counting_facts(monkeypatch)

    answer = wait(monkeypatch, game, alice)

    assert "scripts" in answer, answer
    ids = {entry["id"] for entry in answer["scripts"]["applicable"]}
    assert ids == {"drop-unlocks-a", "drop-unlocks-b"}, answer["scripts"]
    assert calls["n"] == 1, f"two facts-needing plays cost {calls['n']} facts fetches"


def test_a_failed_facts_fetch_drops_only_the_play_that_needed_it_from_the_hint(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("needs-facts"),
        land_script("plain-drop", priority=10),
    )
    broken_facts(monkeypatch)

    answer = wait(monkeypatch, game, alice)

    assert "scripts" in answer, answer
    [entry] = answer["scripts"]["applicable"]
    assert entry["id"] == "plain-drop"
    assert "call" in entry, entry


def test_a_failed_facts_fetch_adds_a_skip_note_to_the_hint(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dropped play above must not go unmentioned: the hint names it and
    the HTTP status/reason the facts fetch failed with, the same way the S2
    arming judge's own `armed_facts_unavailable` does."""
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("needs-facts"),
        land_script("plain-drop", priority=10),
    )
    broken_facts(monkeypatch)

    answer = wait(monkeypatch, game, alice)

    assert "scripts" in answer, answer
    note = answer["scripts"]["note"]
    assert "needs-facts" in note
    assert "404" in note


def test_armable_never_fetches_facts(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A regression guard rather than a red test: a play whose `when` matches
    the board but whose seat does not hold priority is judged for `armable`
    only, which never evaluates its conditions, so it must never pay the
    facts fetch."""
    force_turn_position(game, Step.UPKEEP, "bob")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    either_upkeep = {"whose_turn": "either", "steps": ["upkeep"], "stack": "empty"}
    register(client, game, alice, _unlocks_land_script("upkeep-unlocks", when=either_upkeep))
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    state = {**seat.fetch_state(), "priority_holder": "bob"}
    calls = counting_facts(monkeypatch)

    hint = script_tools.applicable_hint(seat, seats.script_corpora, state)

    assert hint is not None
    assert [entry["id"] for entry in hint["armable"]] == ["upkeep-unlocks"], hint
    assert calls["n"] == 0, f"armable cost {calls['n']} facts fetches"


# -- the S2 arming judge ------------------------------------------------------


def test_the_arming_judge_fetches_facts_once_for_every_armed_play(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("drop-unlocks-a", priority=50),
        _unlocks_land_script("drop-unlocks-b", priority=40),
    )
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    calls = counting_facts(monkeypatch)

    judged, _ = arming._judge_round(
        seat,
        seats.script_corpora,
        ["drop-unlocks-a", "drop-unlocks-b"],
        {"opposing_archetype": "*"},
    )

    assert judged["drop-unlocks-a"]["applies"] is True, judged
    assert judged["drop-unlocks-b"]["applies"] is True, judged
    assert calls["n"] == 1, f"two armed facts-needing plays cost {calls['n']} facts fetches"


def test_the_arming_judge_marks_only_the_play_needing_missing_facts(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("needs-facts"),
        land_script("plain-drop", priority=10),
    )
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    broken_facts(monkeypatch)

    judged, _ = arming._judge_round(
        seat, seats.script_corpora, ["needs-facts", "plain-drop"], {"opposing_archetype": "*"}
    )

    affected = judged["needs-facts"]
    assert affected["applies"] is False
    assert affected["failing_condition"]["list"] == "hypothetical"
    assert "404" in affected["failing_condition"]["seen"]
    assert judged["plain-drop"]["applies"] is True, judged


def test_arm_surfaces_scripts_it_skipped_for_unavailable_facts(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_judge_round` already marks a facts-needing play not applicable when
    the fetch fails (test above); `arm()` (API-7: judges only, never runs
    anything) must not drop that fact on the floor the same as any other
    non-applying script - it names the skipped id and the HTTP status/reason
    back on `armed_facts_unavailable`."""
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(client, game, alice, _unlocks_land_script("needs-facts"))
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    broken_facts(monkeypatch)

    result = arming.arm(
        seat,
        seats.script_corpora,
        arm=["needs-facts"],
        arm_reasoning="the human is thinking; arm this so I can act the moment it is legal",
    )

    assert isinstance(result, dict), result
    assert result["applying"] == []
    [skip] = result["armed_facts_unavailable"]
    assert skip["id"] == "needs-facts"
    assert "404" in skip["reason"]


# -- cost: one computation per round, none for a play already ruled out --------


def recording_horizons(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    asked: list[str | None] = []
    real = Seat.hypothetical_facts

    def recording(self: Seat, *, horizon: str | None = None) -> dict[str, Any]:
        asked.append(horizon)
        return real(self, horizon=horizon)

    monkeypatch.setattr(Seat, "hypothetical_facts", recording)
    return asked


def next_turn_script(script_id: str, **over: Any) -> dict[str, Any]:
    doc = _unlocks_land_script(script_id, **over)
    doc["true"][0]["select"] = {"types_all": ["Land"], "unlocks_next": True}
    return doc


def test_one_next_turn_fetch_serves_plain_plays_too(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    register(
        client,
        game,
        alice,
        _unlocks_land_script("plain", priority=50),
        next_turn_script("horizon", priority=40),
    )
    asked = recording_horizons(monkeypatch)

    answer = wait(monkeypatch, game, alice)

    ids = [entry["id"] for entry in answer["scripts"]["applicable"]]
    assert ids == ["plain", "horizon"], answer["scripts"]
    assert asked == ["next_turn"]

    asked.clear()
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    judged, _ = arming._judge_round(
        seat, seats.script_corpora, ["plain", "horizon"], {"opposing_archetype": "*"}
    )
    assert list(judged) == ["plain", "horizon"]
    assert all(entry["applies"] for entry in judged.values()), judged
    assert asked == ["next_turn"]


def test_the_next_turn_answer_holds_the_plain_one_unchanged(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    seat = wired(monkeypatch, game).seat_for(alice)
    assert seat is not None

    plain = seat.hypothetical_facts()["cards"]
    wide = seat.hypothetical_facts(horizon="next_turn")["cards"]

    added = ("payable_any", "unlocks_next")
    assert plain == {
        card: {key: value for key, value in facts.items() if key not in added}
        for card, facts in wide.items()
    }


def test_a_play_another_condition_rules_out_fetches_no_facts(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    script = _unlocks_land_script("late-game")
    # Listed after the facts condition, and still enough to skip the fetch.
    script["true"].append(
        {
            "kind": "count",
            "zone": "battlefield",
            "side": "me",
            "op": ">=",
            "n": 5,
            "select": {"types_all": ["Land"]},
        }
    )
    register(client, game, alice, script)
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None
    asked = recording_horizons(monkeypatch)

    listed = script_tools.listing(seat, seats.script_corpora)
    ran = run_script(
        seat, script_id="late-game", reasoning="test", corpora=seats.script_corpora, wait=False
    )

    assert isinstance(listed, dict)
    assert listed["applicable"] == []
    assert listed["scripts"][0]["failing_condition"]["index"] == 1, listed
    assert ran.script_exit.exit is Exit.NOT_APPLICABLE, ran.to_dict()
    assert asked == []


def test_a_skipped_all_of_with_an_input_still_asks_for_the_input(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    alice = seat_uid(game, "alice")
    unlocks_hand(client, game)
    script = land_script("asks-race")
    script["false"] = [
        {
            "kind": "all_of",
            "conditions": [
                {
                    "kind": "count",
                    "zone": "hand",
                    "side": "me",
                    "op": ">=",
                    "n": 1,
                    "select": {"unlocks": True},
                },
                {"kind": "input", "name": "race", "op": "eq", "value": True},
            ],
        },
        {"kind": "life", "side": "opponent", "op": ">=", "n": 1},
    ]
    register(client, game, alice, script)
    seats = wired(monkeypatch, game)
    seat = seats.seat_for(alice)
    assert seat is not None

    ran = run_script(
        seat,
        script_id="asks-race",
        reasoning="test",
        corpora=seats.script_corpora,
        declared_inputs=[{**PREFERENCE, "name": "race", "required": True}],
        wait=False,
    )

    assert ran.script_exit.exit is Exit.NEEDS_INPUT, ran.to_dict()
