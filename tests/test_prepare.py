"""Preparing while the opponent holds priority: the wake, the one `prepare` call, how long an
armed play stays armed, and the places written plays free and are remembered."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import force_turn_position
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_cast_cost_choices import answer
from test_mcp_input_required import call_tool, wired
from test_playscript_runtime import REASONING, land_script, register, seat_uid

from magic_cards_model_api import records, seat_brief, session_scripts
from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.playscripts import prepared
from magic_cards_model_api.playscripts.schema import Play
from magic_cards_model_api.store import store


def test_the_wait_wakes_once_to_prepare_and_the_prepared_play_stays_armed(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    seats, _ = wired(client, monkeypatch, game)
    server = build_server(seats, prepare=True)
    alice = seat_uid(game, "alice")
    register(client, game, alice, land_script("land"))

    woken = answer(call_tool(server, "wait_for_priority", {"player_uid": alice}))
    again = answer(call_tool(server, "wait_for_priority", {"player_uid": alice}))

    assert woken["wake_reason"] == prepared.WAKE_REASON
    assert again["wake_reason"] != prepared.WAKE_REASON
    seats.background.stop(alice)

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
