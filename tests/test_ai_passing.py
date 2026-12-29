"""The AI seat's `pass_until` destinations and stops: the same rules, and so the
same outcomes, as the player's passing runs on the same board."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from conftest import add_card, force_turn_position, state
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step
from test_autopass import a_bear_that_can_attack, answer_text, wired
from test_pass_surface import a_server_only_introspected
from test_seat_runs import act, libraries, passing, uid

from magic_cards_model_api import seat_cli, seat_runs, seatkit
from magic_cards_model_api.mcp import build_server
from magic_cards_model_api.store import store


@pytest.fixture(autouse=True)
def by_hand(client: TestClient) -> None:
    seat_runs.driver.stop()


def bob_moves(client: TestClient, game_id: str, attack: list[str]) -> None:
    board = state(client, game_id)
    pending = board["pending_decision"]
    if pending:
        assert pending["player"] == "bob", pending
        response = client.post(
            f"/api/games/{game_id}/actions/attack",
            params={"uid": uid(game_id, "bob")},
            json={"attackers": [{"card_id": a, "defender": "alice"} for a in attack]},
        )
        assert response.status_code == 200, response.text
        seat_runs.driver.drain()
    elif board["priority_holder"] == "bob":
        act(client, game_id, "actions/pass-priority", "bob")


def run_as_player(
    client: TestClient, game_id: str, until: str, stops: dict[str, str] | None, attack: list[str]
) -> None:
    if stops is not None:
        passing(client, game_id, "PUT", stops=stops)
    view = passing(client, game_id, "POST", "/run", until=until)
    for _ in range(80):
        if view["run"] is None:
            return
        bob_moves(client, game_id, attack)
        view = passing(client, game_id)
    raise AssertionError("the player's run never ended")


def run_as_ai(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    game_id: str,
    until: str,
    stops: dict[str, str] | None,
    attack: list[str],
) -> None:
    seats, uids = wired(monkeypatch, game_id)
    alice = seats.seat_for(uids["alice"])
    if stops is not None:
        alice.set_stops(stops)
    resume = None
    for _ in range(80):
        result = seatkit.pass_until(alice, until=until, resume=resume)
        if result["finished"]:
            return
        resume = result["resume"]
        bob_moves(client, game_id, attack)
    raise AssertionError("the AI's run never ended")


#: (until, start step, whose turn, stops, bob attacks, where it ends: active, step, turns on)
SCENARIOS = {
    "something, default stops, own turn": (
        ("something", Step.UPKEEP, "alice", None, False),
        ("alice", "precombat_main", 0),
    ),
    "something, default stops, their turn": (
        ("something", Step.UPKEEP, "bob", None, False),
        ("bob", "declare_attackers", 0),
    ),
    "something, a ticked stop": (
        ("something", Step.UPKEEP, "alice", {"end_of_combat": "mine"}, False),
        ("alice", "end_of_combat", 0),
    ),
    "something never plays an own turn away": (
        ("something", Step.PRECOMBAT_MAIN, "alice", {}, False),
        ("alice", "upkeep", 2),
    ),
    "something, attacked": (
        ("something", Step.BEGINNING_OF_COMBAT, "bob", {}, True),
        ("bob", "declare_blockers", 0),
    ),
    "my turn": (("my_turn", Step.UPKEEP, "bob", None, False), ("alice", "upkeep", 1)),
    "end of turn": (("end_of_turn", Step.UPKEEP, "alice", None, False), ("alice", "end_step", 0)),
    "stack empty": (("stack_empty", Step.UPKEEP, "bob", None, False), ("bob", "upkeep", 0)),
}


@pytest.mark.parametrize("side", ["player", "ai"])
@pytest.mark.parametrize("name", SCENARIOS)
def test_a_destination_ends_where_the_players_run_ends(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, side: str, name: str
) -> None:
    (until, step, active, stops, attacks), (ends_active, ends_step, turns_on) = SCENARIOS[name]
    libraries(client, game)
    force_turn_position(game, step, active)
    attack: list[str] = []
    if attacks:
        attack = [a_bear_that_can_attack(client, game, "bob")]
    if until == "stack_empty":
        add_card(client, game, "Mountain", "bob", "battlefield")
        add_card(client, game, "Lightning Bolt", "bob", "hand")
        act(client, game, "actions/cast", "bob", card="Lightning Bolt", targets=["alice"])
        act(client, game, "actions/pass-priority", "bob")
    before = state(client, game)["turns_taken"]

    if side == "player":
        run_as_player(client, game, until, stops, attack)
    else:
        run_as_ai(client, monkeypatch, game, until, stops, attack)

    board = state(client, game)
    assert (board["active_player"], board["step"]) == (ends_active, ends_step)
    assert board["turns_taken"] - before == turns_on
    assert board["stack"] == []


def test_stops_outlive_the_session_and_count_from_the_next_window(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    seats, uids = wired(monkeypatch, game)
    first = seats.seat_for(uids["alice"])
    first.set_stops({})
    started = seatkit.pass_until(first, until="something")
    assert started["finished"] is False
    assert seatkit.autopass_destination("", "", "mine", started["resume"]) == (
        "something",
        "",
        "mine",
        None,
    )

    later = wired(monkeypatch, game)[0].seat_for(uids["alice"])
    later.set_stops({"end_of_combat": "theirs"})
    assert later.stops() == {"stops": {"end_of_combat": "theirs"}}
    resume = started["resume"]
    for _ in range(20):
        bob_moves(client, game, [])
        result = seatkit.pass_until(later, until="something", resume=resume)
        if result["finished"]:
            break
        resume = result["resume"]

    assert result["until"] == {"until": "something"}
    assert result["stopped_because"] == "stop at their end of combat"


def test_an_ai_seats_stops_are_its_own(
    client: TestClient, game: str, admin_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owners = {"passing": {"stops": {"draw": "both"}}}
    monkeypatch.setattr(type(store), "owner_user_id", lambda self, game_id: "owner")
    monkeypatch.setattr(
        type(store), "get_user_preferences", lambda self, user: {"preferences": owners}
    )
    store.register_ai_players(game, ["bob"])
    path = f"/api/games/{game}/stops"
    bob = {"uid": uid(game, "bob")}

    new_player = {
        "precombat_main": "mine",
        "declare_attackers": "both",
        "postcombat_main": "mine",
        "end_step": "theirs",
    }
    assert client.get(path, params=bob).json() == {"stops": new_player}
    client.put(path, params=bob, json={"stops": {"upkeep": "mine"}})
    alice = client.get(path, params={"uid": uid(game)}).json()
    assert alice == {"stops": {"draw": "both"}}
    assert client.get(path, params={"key": admin_key}).status_code == 404
    assert client.get(f"/api/games/{game}/passing", params=bob).status_code == 422
    assert store.get_seat_run(game, "bob").run is None


@pytest.mark.parametrize(
    ("arguments", "says"),
    [
        ({}, "say where to stop"),
        ({"until": "step"}, "needs a `step`"),
        ({"until": "my_turn", "step": "upkeep"}, "takes no `step`"),
        ({"until": "something", "whose_turn": "opponent"}, "takes no `whose_turn`"),
        ({"until": "soon"}, "is not a destination"),
    ],
)
def test_a_contradicting_destination_is_refused(arguments: dict[str, Any], says: str) -> None:
    *_, problem = seatkit.autopass_destination(
        arguments.get("until", ""),
        arguments.get("step", ""),
        arguments.get("whose_turn", "mine"),
        None,
    )
    assert problem is not None and says in problem


def a_bolt_on_the_stack(client: TestClient, game_id: str) -> None:
    add_card(client, game_id, "Mountain", "bob", "battlefield")
    add_card(client, game_id, "Lightning Bolt", "bob", "hand")
    act(client, game_id, "actions/cast", "bob", card="Lightning Bolt", targets=["alice"])


def alice_can_answer(client: TestClient, game_id: str) -> None:
    add_card(client, game_id, "Mountain", "alice", "battlefield")
    add_card(client, game_id, "Lightning Bolt", "alice", "hand")


@pytest.mark.parametrize("until", ["something", "my_turn", "end_of_turn", "stack_empty"])
def test_a_destination_stops_for_an_opposing_spell_the_seat_can_answer(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, until: str
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    alice_can_answer(client, game)
    if until == "stack_empty":
        a_bolt_on_the_stack(client, game)
    seats, uids = wired(monkeypatch, game)
    alice = seats.seat_for(uids["alice"])
    started = seatkit.pass_until(alice, until=until)
    assert started["finished"] is False, started["stopped_because"]

    a_bolt_on_the_stack(client, game)
    act(client, game, "actions/pass-priority", "bob")
    result = seatkit.pass_until(alice, until=until, resume=started["resume"])

    assert result["finished"] is True and result["passes"] == 0
    assert "something new went on the stack" in result["stopped_because"]


@pytest.mark.parametrize("change", [{"until": "something"}, {"step": "precombat_main"}])
def test_another_destination_keeps_what_the_seat_has_not_answered(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, change: dict[str, str]
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    alice_can_answer(client, game)
    seats, uids = wired(monkeypatch, game)
    alice = seats.seat_for(uids["alice"])
    started = seatkit.pass_until(alice, until="my_turn")

    a_bolt_on_the_stack(client, game)
    act(client, game, "actions/pass-priority", "bob")
    until = change.get("until", "step")
    result = seatkit.pass_until(
        alice, until=until, until_step=change.get("step", ""), resume=started["resume"]
    )

    assert "something new went on the stack" in result["stopped_because"]
    assert result["passes"] == 0


def test_resume_alone_continues_a_run_to_a_step(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    seats, uids = wired(monkeypatch, game)
    alice = seats.seat_for(uids["alice"])
    first = seatkit.pass_until(alice, until="something")
    moved = seatkit.pass_until(
        alice, until_step="end_step", whose_turn="opponent", resume=first["resume"]
    )

    assert seatkit.autopass_destination("", "", "mine", moved["resume"]) == (
        ("step", "end_step", "opponent", None)
    )


def test_an_unticked_main_phase_is_warned_about_and_an_advisor_refused(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seats, uids = wired(monkeypatch, game)
    alice = seats.seat_for(uids["alice"])
    assert "no own main phase" in alice.set_stops({"end_step": "theirs"})["warning"]
    assert "warning" not in alice.set_stops({"postcombat_main": "both"})

    alice.advise = True
    assert "advisor" in alice.set_stops({})["reason"]


def call(server: Any, name: str, **arguments: Any) -> dict[str, Any]:
    return json.loads(answer_text(asyncio.run(server.call_tool(name, arguments))))


def test_the_tool_and_the_command_pass_on_the_destination(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    seats, uids = wired(monkeypatch, game)

    answer = call(build_server(seats), "pass_until", player_uid=uids["alice"], until="my_turn")
    assert answer["until"] == {"until": "my_turn"}

    argv = ["--uid", uids["alice"], "--game", game, "pass-until", "--until", "end_of_turn"]
    assert seat_cli.run(argv) == 0
    assert json.loads(capsys.readouterr().out)["until"] == {"until": "end_of_turn"}


def test_setting_stops_leaves_the_background_run_going(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    seats, uids = wired(monkeypatch, game)
    server = build_server(seats)
    answer = call(server, "pass_until", player_uid=uids["alice"], until="something")
    assert answer["background"]["now_running"] is True

    call(server, "set_stops", player_uid=uids["alice"], stops={"precombat_main": "mine"})

    assert seats.background.status(uids["alice"]) == "running"
    seats.background.stop(uids["alice"])


def test_a_game_still_in_its_pregame_ends_the_run(client: TestClient, game: str) -> None:
    board = {**state(client, game, uid=uid(game)), "pregame": {}}
    run = seatkit.start_destination(None, board, "something")
    reason = seatkit.destination_stop_reason(board, run, "alice", {"mine": [], "theirs": []})
    assert reason is not None and "pregame" in reason


def test_the_tools_are_served() -> None:
    tools = {
        t.name: t.input_schema
        for t in asyncio.run(build_server(a_server_only_introspected()).list_tools())
    }
    assert {"player_uid", "stops"} <= set(tools["set_stops"]["properties"])
    assert "until" in tools["pass_until"]["properties"]
    assert "step" not in tools["pass_until"].get("required", [])


SOURCES: dict[str, dict[str, str]] = {
    "step": {"until_step": "end_step", "whose_turn": "opponent"},
    "something": {"until": "something"},
    "my_turn": {"until": "my_turn"},
    "end_of_turn": {"until": "end_of_turn"},
    "stack_empty": {"until": "stack_empty"},
}


def both_pass(client: TestClient, game_id: str, first: str) -> None:
    second = "alice" if first == "bob" else "bob"
    act(client, game_id, "actions/pass-priority", first)
    act(client, game_id, "actions/pass-priority", second)


def a_waiting_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, game_id: str, source: str
) -> tuple[Any, dict[str, Any]]:
    """A run to `source`, handed back on bob's turn with his Bolt known, which
    then resolves."""
    libraries(client, game_id)
    force_turn_position(game_id, Step.UPKEEP, "bob")
    a_bolt_on_the_stack(client, game_id)
    seats, uids = wired(monkeypatch, game_id)
    alice = seats.seat_for(uids["alice"])
    started = seatkit.pass_until(alice, **SOURCES[source])
    assert started["finished"] is False, started["stopped_because"]
    both_pass(client, game_id, "bob")
    assert state(client, game_id)["stack"] == []
    return alice, started["resume"]


def a_block_question(client: TestClient, game_id: str) -> None:
    bear = a_bear_that_can_attack(client, game_id, "bob")
    add_card(client, game_id, "Grizzly Bears", "alice", "battlefield")
    force_turn_position(game_id, Step.BEGINNING_OF_COMBAT, "bob")
    both_pass(client, game_id, "bob")
    response = client.post(
        f"/api/games/{game_id}/actions/attack",
        params={"uid": uid(game_id, "bob")},
        json={"attackers": [{"card_id": bear, "defender": "alice"}]},
    )
    assert response.status_code == 200, response.text
    both_pass(client, game_id, "bob")


def an_attack_question(client: TestClient, game_id: str) -> None:
    a_bear_that_can_attack(client, game_id, "alice")
    force_turn_position(game_id, Step.BEGINNING_OF_COMBAT, "alice")
    both_pass(client, game_id, "alice")


def an_unanswered_object(client: TestClient, game_id: str) -> None:
    alice_can_answer(client, game_id)
    a_bolt_on_the_stack(client, game_id)
    act(client, game_id, "actions/pass-priority", "bob")


WAITING = {
    "block": (a_block_question, "declare_blockers"),
    "attack": (an_attack_question, "declare_attackers"),
    "object": (an_unanswered_object, None),
}


@pytest.mark.parametrize("waiting", WAITING)
@pytest.mark.parametrize("target", SOURCES)
@pytest.mark.parametrize("source", SOURCES)
def test_no_change_of_destination_passes_what_waits_for_the_seat(
    client: TestClient,
    game: str,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    target: str,
    waiting: str,
) -> None:
    alice, resume = a_waiting_run(client, monkeypatch, game, source)
    arrange, question = WAITING[waiting]
    arrange(client, game)
    change: dict[str, Any] = dict(SOURCES[target])
    if target == "step":
        if source != "step":
            change = {"until_step": "postcombat_main", "whose_turn": "any"}
        change |= {"stop_when_attacked": True, "stop_when_you_can_attack": True}

    result = seatkit.pass_until(alice, resume=resume, **change)

    board = state(client, game)
    assert result["finished"] is True and result["passes"] == 0, result["stopped_because"]
    if question:
        assert board["pending_decision"]["kind"] == question, result["stopped_because"]
    else:
        assert board["stack"], result["stopped_because"]


@pytest.mark.parametrize("front", ["tool", "command"])
@pytest.mark.parametrize("asked", [None, False])
def test_resume_alone_keeps_the_switches_and_a_given_one_wins(
    client: TestClient,
    game: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    front: str,
    asked: bool | None,
) -> None:
    alice, _ = a_waiting_run(client, monkeypatch, game, "something")
    started = seatkit.pass_until(
        alice, until_step="end_step", whose_turn="opponent", stop_when_attacked=True
    )
    a_block_question(client, game)

    if front == "tool":
        seats = wired(monkeypatch, game)[0]
        extra = {} if asked is None else {"stop_when_attacked": asked}
        call(
            build_server(seats),
            "pass_until",
            player_uid=alice.uid,
            resume=json.dumps(started["resume"]),
            **extra,
        )
    else:
        argv = ["--uid", alice.uid, "--game", game, "pass-until"]
        argv += ["--resume", json.dumps(started["resume"])]
        argv += [] if asked is None else ["--no-stop-when-attacked"]
        assert seat_cli.run(argv) == 0, capsys.readouterr().out

    waiting = state(client, game)["pending_decision"]
    assert (waiting is not None and waiting["kind"] == "declare_blockers") is (asked is None)
