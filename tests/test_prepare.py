"""Preparing while the opponent holds priority: the wake, the one `prepare` call, how long an
armed play stays armed, and the places written plays free and are remembered."""

from __future__ import annotations

import time
from typing import Any

import pytest
from conftest import add_card, force_turn_position, state
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_autopass import stage_an_attack_on_bob
from test_cast_cost_choices import answer, hand_id, lands
from test_mcp_input_required import call_tool, wired
from test_playscript_runtime import REASONING, land_script, register, seat_uid

from magic_cards_model_api import audit, records, seat_brief, session_scripts
from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.playscripts import arming, prepared
from magic_cards_model_api.playscripts.schema import Play
from magic_cards_model_api.store import store


def test_the_wait_wakes_once_to_prepare_and_the_prepared_play_stays_armed(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    seats, _ = wired(client, monkeypatch, game)
    server = build_server(seats, with_prepare=True)
    alice = seat_uid(game, "alice")
    register(client, game, alice, land_script("land"))

    woken = answer(call_tool(server, "wait_for_priority", {"player_uid": alice}))
    again = answer(call_tool(server, "wait_for_priority", {"player_uid": alice}))

    assert woken["wake_reason"] == prepared.WAKE_REASON
    assert again["wake_reason"] != prepared.WAKE_REASON
    seats.background.stop(alice)
    caplog.set_level("INFO", logger="mcm.mcp")

    arguments = {
        "player_uid": alice,
        "reasoning": REASONING,
        "arm": "land",
        "plays": [land_script("mine"), {"id": "broken"}],
        "plan": "Land first.",
        "expecting": "a creature",
        "because": "open mana",
        "my_role": "control",
    }
    result = answer(call_tool(server, "prepare", arguments))

    assert result["armed"] == ["land", "adhoc-1"]
    assert result["errors"][0]["play"] == 1
    assert result["plan"]["declared"] is True
    assert seats.armed_plays[alice]["arm"] == ["land", "adhoc-1"]
    too_many = call_tool(server, "prepare", {**arguments, "arm": "a,b"})
    assert "at most 3" in too_many.content[0].text
    assert [line for line in caplog.messages if line.startswith("prepare ")] == [
        f"prepare seat={alice[:8]} armed=2 written=1 refused=1",
        f"prepare seat={alice[:8]} armed=0 written=0 refused=4",
    ]


@pytest.mark.parametrize(
    ("own_turns", "own_turn_now", "expected"),
    [(2, False, False), (3, True, False), (3, False, True), (4, True, True)],
)
def test_armed_until_the_end_of_the_next_own_turn(
    own_turns: int, own_turn_now: bool, expected: bool
) -> None:
    assert prepared.expired(2, own_turns, own_turn_now) is expected


def test_an_expired_play_that_never_ran_frees_its_place_but_not_its_id(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(records, "MAX_ADHOC_SCRIPTS", 1)
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    alice = seat_uid(game, "alice")
    assert records.stage_adhoc_script(game, alice, land_script("x"), REASONING)["id"] == "adhoc-1"
    with pytest.raises(records.InvalidScripts):
        records.stage_adhoc_script(game, alice, land_script("x"), REASONING)

    monkeypatch.setattr(prepared, "expired", lambda *_: True)
    assert records.stage_adhoc_script(game, alice, land_script("x"), REASONING)["id"] == "adhoc-2"
    assert [doc["id"] for doc in store.scripts(game, alice)["scripts"]] == ["adhoc-2"]


def test_the_writer_gets_the_written_plays_that_ran() -> None:
    def row(seq: int, action: str, **detail: Any) -> dict[str, Any]:
        return {"seq": seq, "payload": {"action": action, "detail": {"seat": "bot", **detail}}}

    rows = [
        row(1, "script_staged", id="adhoc-1", play=land_script("x")),
        row(2, "script_staged", id="adhoc-2", play=land_script("y")),
        row(3, "script_run", script_id="adhoc-2"),
    ]

    assert [play["id"] for play in session_scripts._written_and_ran(rows, "bot")] == ["adhoc-2"]


def test_the_brief_examples_are_valid_plays() -> None:
    for example in seat_brief.PLAY_EXAMPLES:
        Play.model_validate_json(example)
    assert "{examples}" in seat_brief.SCRIPTS_PARAGRAPH
    seat_brief.SCRIPTS_PARAGRAPH.format(examples="")


def seated(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, who: str = "alice"
) -> tuple[Any, Any, str]:
    seats, _ = wired(client, monkeypatch, game)
    uid = seat_uid(game, who)
    register(client, game, uid, land_script("land"))
    return seats, build_server(seats, with_prepare=True), uid


def background_over(seats: Any, uid: str) -> str:
    run = seats.background._runs[uid]
    run.thread.join(timeout=10)
    return run.status


@pytest.mark.parametrize("tool", ["wait_for_priority", "pass_until"])
def test_passing_while_preparing_leaves_an_answerable_spell_on_the_stack(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    seats, server, alice = seated(client, game, monkeypatch)
    lands(client, game, "Mountain", 1, "alice")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    lands(client, game, "Forest", 2, "bob")
    add_card(client, game, "Grizzly Bears", "bob", "hand")
    bears = hand_id(client, game, "Grizzly Bears", "bob")
    client.post(f"/api/games/{game}/actions/cast", json={"player": "bob", "card_id": bears})
    arguments = {"player_uid": alice} | ({"step": "upkeep"} if tool == "pass_until" else {})

    woken = answer(call_tool(server, tool, arguments))
    client.post(f"/api/games/{game}/actions/pass-priority", json={"player": "bob"})

    assert woken["wake_reason"] == prepared.WAKE_REASON
    if tool == "wait_for_priority":
        assert background_over(seats, alice) == "halted"
    else:
        background_over(seats, alice)
    assert [obj["name"] for obj in state(client, game)["stack"]] == ["Grizzly Bears"]


def test_passing_while_preparing_stops_where_the_seat_has_a_choice(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seats, server, bob = seated(client, game, monkeypatch, "bob")
    stage_an_attack_on_bob(client, game)
    lands(client, game, "Mountain", 1, "bob")
    add_card(client, game, "Lightning Bolt", "bob", "hand")
    woken = answer(call_tool(server, "wait_for_priority", {"player_uid": bob}))
    assert woken["wake_reason"] == prepared.WAKE_REASON
    client.post(f"/api/games/{game}/actions/pass-priority", json={"player": "alice"})

    assert background_over(seats, bob) == "halted"
    assert state(client, game)["priority_holder"] == "bob"


def test_a_held_pass_until_wakes_to_prepare(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    seats, server, alice = seated(client, game, monkeypatch)
    seat = seats.seat_for(alice)
    seats.prepare_woke[alice] = prepared.signature(seat.fetch_state(), "alice")
    monkeypatch.setattr(time, "sleep", lambda _: lands(client, game, "Forest", 1, "bob"))
    arguments = {"player_uid": alice, "step": "upkeep", "max_seconds": 5}

    woken = answer(call_tool(server, "pass_until", arguments))
    seats.background.stop(alice)

    assert woken["wake_reason"] == prepared.WAKE_REASON
    assert woken["resume"]


def test_an_action_that_hands_priority_over_wakes_to_prepare(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    seats, server, alice = seated(client, game, monkeypatch)
    lands(client, game, "Forest", 2, "alice")
    add_card(client, game, "Grizzly Bears", "alice", "hand")
    bears = hand_id(client, game, "Grizzly Bears", "alice")

    result = answer(
        call_tool(server, "cast", {"player_uid": alice, "card": bears, "reasoning": REASONING})
    )

    assert result["wake_reason"] == prepared.WAKE_REASON


def test_an_armed_play_is_not_judged_after_the_next_own_turn(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    seats, _, alice = seated(client, game, monkeypatch)
    seat = seats.seat_for(alice)
    add_card(client, game, "Forest", "alice", "hand")
    now = prepared.own_turns(seat.fetch_state(), "alice")

    def judge(armed_at: int) -> Any:
        return arming.arm(
            seat,
            seats.script_corpora,
            arm=prepared.Kept(["land"], armed_at),
            arm_reasoning=REASONING,
        )

    assert judge(now)["applying"] == ["land"]
    assert judge(now - 2) is None


def test_a_refused_plan_returns_at_once(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    _, server, alice = seated(client, game, monkeypatch)

    result = answer(
        call_tool(server, "prepare", {"player_uid": alice, "reasoning": "x", "plan": "p"})
    )

    assert result["plan"]["allowed"] is False
    assert "wake_reason" not in result


@pytest.mark.parametrize(("row", "freed"), [("script_run_offered", True), ("script_run", False)])
def test_only_a_run_or_armed_play_keeps_its_place(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, row: str, freed: bool
) -> None:
    monkeypatch.setattr(records, "MAX_ADHOC_SCRIPTS", 1)
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    alice = seat_uid(game, "alice")
    records.stage_adhoc_script(game, alice, land_script("x"), REASONING)
    audit.record(game, row, seat="alice", script_id="adhoc-1")
    monkeypatch.setattr(prepared, "expired", lambda *_: True)
    with pytest.raises(records.InvalidScripts):
        records.stage_adhoc_script(game, alice, land_script("x"), REASONING, ["adhoc-1"])

    if freed:
        records.stage_adhoc_script(game, alice, land_script("x"), REASONING)
    else:
        with pytest.raises(records.InvalidScripts):
            records.stage_adhoc_script(game, alice, land_script("x"), REASONING)
