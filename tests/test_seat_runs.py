"""Passing on the server, through the real API and engine."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from conftest import add_card, find, force_turn_position, state
from fastapi.testclient import TestClient
from magic_cards_model.machines import Step

from magic_cards_model_api import seat_runs
from magic_cards_model_api.store import store

#: Nothing passes by itself and nothing is ticked.
QUIET: dict[str, Any] = {"stops": {}, "auto_pass_nothing": False}


@pytest.fixture(autouse=True)
def by_hand(client: TestClient) -> None:
    """No thread: each test drains the passer itself."""
    seat_runs.driver.stop()


def uid(game_id: str, player: str = "alice") -> str:
    return next(u for u, name in store.seat_uids(game_id).items() if name == player)


def passing(
    client: TestClient, game_id: str, method: str = "GET", path: str = "", **body: Any
) -> dict[str, Any]:
    """Call one passing route, let the server act, and read the seat's view."""
    if method != "GET":
        response = client.request(
            method,
            f"/api/games/{game_id}/passing{path}",
            params={"uid": uid(game_id)},
            json=body if method != "DELETE" else None,
        )
        assert response.status_code == 200, response.text
    seat_runs.driver.drain()
    return client.get(f"/api/games/{game_id}/passing", params={"uid": uid(game_id)}).json()


def act(client: TestClient, game_id: str, path: str, player: str, **body: Any) -> dict[str, Any]:
    response = client.post(
        f"/api/games/{game_id}/{path}",
        params={"uid": uid(game_id, player)},
        json={"player": player, **body},
    )
    assert response.status_code == 200, response.text
    seat_runs.driver.drain()
    return response.json()


def bob_passes(client: TestClient, game_id: str) -> dict[str, Any]:
    return act(client, game_id, "actions/pass-priority", "bob")


def server_passes(game_id: str) -> int:
    return sum(
        row["payload"].get("action") == "pass_priority"
        and row["payload"].get("reasoning") == seat_runs.REASONING
        for row in store.records(game_id)
    )


def bolt(client: TestClient, game_id: str, player: str = "alice") -> str:
    add_card(client, game_id, "Mountain", player, "battlefield")
    add_card(client, game_id, "Lightning Bolt", player, "hand")
    board = state(client, game_id, uid=uid(game_id, player))
    return find(board["hands"][player], "Lightning Bolt")["id"]


def libraries(client: TestClient, game_id: str) -> None:
    for player in ("alice", "bob"):
        for _ in range(3):
            add_card(client, game_id, "Mountain", player, "library")


def test_a_cast_without_keep_priority_passes_once(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    card = bolt(client, game)
    passing(client, game, "PUT", keep_priority=False, **QUIET)
    act(client, game, "actions/cast", "alice", card_id=card, targets=["bob"])
    assert server_passes(game) == 1
    assert state(client, game)["priority_holder"] == "bob"
    bob_passes(client, game)
    assert server_passes(game) == 1


def meddler(client: TestClient, game_id: str, player: str) -> dict[str, Any]:
    """Cast Petrifying Meddler: its cast trigger asks for a target, so the cast pauses."""
    for _ in range(5):
        add_card(client, game_id, "Island", player, "battlefield")
    add_card(client, game_id, "Grizzly Bears", "alice", "battlefield")
    add_card(client, game_id, "Petrifying Meddler", player, "hand")
    board = state(client, game_id)
    lands = [c["id"] for c in board["battlefield"] if c["name"] == "Island"]
    paused = act(
        client,
        game_id,
        "actions/cast",
        player,
        card="Petrifying Meddler",
        mana_sources=lands,
    )
    assert paused["paused"] is True, paused
    return paused["pending_decision"]


def test_a_cast_that_paused_passes_once_when_it_completes(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    passing(client, game, "PUT", keep_priority=False, **QUIET)
    question = meddler(client, game, "alice")
    assert server_passes(game) == 0
    bears = find(state(client, game)["battlefield"], "Grizzly Bears")
    act(
        client,
        game,
        "decide",
        "alice",
        targets=[bears["id"]],
        generation=question["generation"],
    )
    assert server_passes(game) == 1


def test_keep_next_overrides_the_setting_for_one_cast(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    bolt(client, game)
    bolt(client, game)
    first, second = [c["id"] for c in state(client, game, uid=uid(game))["hands"]["alice"]]
    passing(client, game, "PUT", keep_priority=False, keep_next=True, **QUIET)
    act(client, game, "actions/cast", "alice", card_id=first, targets=["bob"])
    assert server_passes(game) == 0
    act(client, game, "actions/cast", "alice", card_id=second, targets=["bob"])
    assert server_passes(game) == 1


def test_a_run_outlives_the_client_and_a_restart(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    assert server_passes(game) == 1
    restarted = seat_runs.Driver()
    monkeypatch.setattr(seat_runs, "driver", restarted)
    restarted.load()
    for _ in range(80):
        restarted.drain()
        if store.get_seat_run(game, "alice").run["goal"] is None:
            break
        if state(client, game)["pending_decision"]:
            client.post(
                f"/api/games/{game}/actions/attack",
                params={"uid": uid(game, "bob")},
                json={"attackers": []},
            )
        else:
            bob_passes(client, game)
    view = passing(client, game)
    assert view["run"] is None
    assert view["stopped_because"] == "your turn"
    assert state(client, game)["active_player"] == "alice"


def test_a_one_time_stop_fires_once(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="step", step="precombat_main")
    bob_passes(client, game)
    view = passing(client, game)
    assert view["stopped_because"] == "stop at precombat main"
    assert view["run"] is None and view["one_time_stops"] == []
    assert state(client, game)["step"] == "precombat_main"


@pytest.mark.parametrize(
    ("stack_stop", "reason"),
    [
        (True, "something new is on the stack"),
        (False, "the object you stopped before is about to resolve"),
    ],
)
def test_the_stack_stop_and_stop_before_an_object_end_a_run(
    client: TestClient, game: str, stack_stop: bool, reason: str
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "bob")
    card = bolt(client, game, "bob")
    passing(client, game, "PUT", on_stack=stack_stop, **QUIET)
    bob_passes(client, game)
    passing(client, game, "POST", "/run", until="my_turn")
    passed = server_passes(game)
    act(client, game, "actions/cast", "bob", card_id=card, targets=["alice"])
    if not stack_stop:
        top = state(client, game)["stack"][0]["id"]
        passing(client, game, "PUT", stop_before=top)
    bob_passes(client, game)
    view = passing(client, game)
    assert view["stopped_because"] == reason
    assert server_passes(game) == passed


def test_a_yield_passes_over_that_object(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    card = bolt(client, game, "bob")
    act(client, game, "actions/cast", "bob", card_id=card, targets=["alice"])
    obj = state(client, game)["stack"][0]
    wanted = {key: obj.get(key) for key in ("controller", "name", "text")}
    passing(client, game, "PUT", yields=[wanted], **QUIET)
    bob_passes(client, game)
    assert server_passes(game) == 1
    assert state(client, game)["stack"] == []


def test_always_yes_answers_the_question_a_run_stopped_on(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    for name, zone in (("Soul's Attendant", "battlefield"), ("Plains", "battlefield")):
        add_card(client, game, name, "alice", zone)
    add_card(client, game, "Savannah Lions", "alice", "hand")
    passing(client, game, "PUT", on_stack=False, keep_priority=True, **QUIET)
    board = state(client, game, uid=uid(game))
    lions = find(board["hands"]["alice"], "Savannah Lions")["id"]
    act(client, game, "actions/cast", "alice", card_id=lions)
    for _ in range(3):
        passing(client, game, "POST", "/run", until="end_of_turn")
        question = state(client, game, uid=uid(game))["pending_decision"]
        if question:
            break
        bob_passes(client, game)
    assert question["kind"] == "may", question
    answer = {
        "name": question["source"],
        "text": state(client, game)["stack"][0].get("text"),
        "prompt": question["prompt"],
        "answer": True,
    }
    passing(client, game, "PUT", auto_answers=[answer])
    assert state(client, game, uid=uid(game))["pending_decision"] is None


def test_the_opponents_question_does_not_end_a_run(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "bob")
    passing(client, game, "PUT", on_stack=False, **QUIET)
    meddler(client, game, "bob")
    view = passing(client, game, "POST", "/run", until="my_turn")
    assert view["run"] == {"until": "my_turn", "passes": 0}


@pytest.mark.parametrize("running", [True, False])
def test_an_attack_with_nothing_is_answered_only_during_a_run(
    client: TestClient, game: str, running: bool
) -> None:
    force_turn_position(game, Step.BEGINNING_OF_COMBAT, "alice")
    add_card(client, game, "Grizzly Bears", "alice", "battlefield", tapped=True)
    seq = passing(client, game, "PUT", **QUIET)["seq"]
    if running:
        passing(client, game, "POST", "/run", until="end_of_turn")
    else:
        act(client, game, "actions/pass-priority", "alice", expected_seq=seq)
    bob_passes(client, game)
    pending = state(client, game)["pending_decision"]
    assert (pending is None) is running, pending
    assert passing(client, game)["server_answers"] is running


def test_auto_pass_when_there_is_nothing_to_do(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    passing(client, game, "PUT", stops={})
    bob_passes(client, game)
    assert server_passes(game) == 1


def test_a_clients_pass_cannot_be_the_second_one(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    old = act(client, game, "actions/pass-priority", "alice")
    assert old["allowed"] is False and "expected_seq" in old["reason"]
    pressed_on = passing(client, game)["seq"]
    assert act(client, game, "actions/pass-priority", "alice", expected_seq=pressed_on)["allowed"]
    late = client.post(
        f"/api/games/{game}/actions/pass-priority",
        params={"uid": uid(game)},
        json={"player": "alice", "expected_seq": pressed_on},
    )
    assert late.status_code == 409
    passing(client, game, "POST", "/run", until="my_turn")
    during = act(client, game, "actions/pass-priority", "alice")
    assert during["allowed"] is False and "stop its run" in during["reason"]
    assert passing(client, game, "DELETE", "/run")["run"] is None


def test_the_thread_passes_by_itself(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    seat_runs.driver.start()
    client.post(
        f"/api/games/{game}/passing/run", params={"uid": uid(game)}, json={"until": "my_turn"}
    )
    for _ in range(100):
        if server_passes(game):
            break
        threading.Event().wait(0.05)
    seat_runs.driver.stop()
    assert server_passes(game) == 1


def test_a_finished_game_leaves_no_run(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    act(client, game, "actions/concede", "bob")
    assert store.get_seat_run(game, "alice").run is None
    seat_runs.driver.drain()
    assert game not in seat_runs.driver._commits


def test_a_seat_reads_only_its_own_passing(client: TestClient, game: str, admin_key: str) -> None:
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    path = f"/api/games/{game}/passing"
    bobs = client.get(path, params={"uid": uid(game, "bob")}).json()
    assert bobs["active"] is False and bobs["run"] is None and bobs["stopped_because"] is None
    assert client.get(path, params={"key": admin_key}).status_code == 404


def test_a_run_to_a_skipped_step_ends_at_once(client: TestClient, game: str) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="step", step="draw")
    bob_passes(client, game)
    view = passing(client, game)
    assert view["stopped_because"] == "that step did not happen"
    assert view["run"] is None and view["one_time_stops"] == []
    assert state(client, game)["step"] == "precombat_main"


def test_the_opponents_refused_cast_does_not_pass_the_priority_we_kept(
    client: TestClient, game: str
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    card = bolt(client, game)
    add_card(client, game, "Grizzly Bears", "bob", "hand")
    passing(client, game, "PUT", stops={})
    act(client, game, "actions/cast", "alice", card_id=card, targets=["bob"])
    bears = find(state(client, game, uid=uid(game, "bob"))["hands"]["bob"], "Grizzly Bears")
    assert act(client, game, "actions/cast", "bob", card_id=bears["id"])["allowed"] is False
    assert server_passes(game) == 0
    seat_runs.driver.rejudge((game, "alice"))
    seat_runs.driver.watch(game, "alice")
    seat_runs.driver.drain()
    assert server_passes(game) == 0


def test_a_refused_cast_after_a_wrong_tap_leaves_the_tap_to_undo(
    client: TestClient, game: str
) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    add_card(client, game, "Steam Vents", "alice", "battlefield")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    passing(client, game, "PUT", stops={})
    bob_passes(client, game)
    mine = state(client, game, uid=uid(game))
    land = find(mine["battlefield"], "Steam Vents")["id"]
    card = find(mine["hands"]["alice"], "Lightning Bolt")["id"]
    tap = act(client, game, "actions/activate", "alice", card_id=land, ability_index=0, color="U")
    assert tap["allowed"], tap
    cast = act(client, game, "actions/cast", "alice", card_id=card, targets=["bob"])
    assert cast["allowed"] is False, cast
    assert server_passes(game) == 0


def test_clearing_yields_keeps_the_board_stop_left(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    passing(client, game, "PUT", **QUIET)
    bob_passes(client, game)
    passing(client, game, "DELETE", "/run")
    passing(client, game, "PUT", auto_pass_nothing=True)
    passing(client, game, "PUT", yields=[])
    assert server_passes(game) == 0


@pytest.mark.parametrize("how", ["refused", "stopped"])
def test_keep_next_does_not_outlive_the_cast_it_was_for(
    client: TestClient, game: str, how: str
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    passing(client, game, "PUT", keep_next=False, **QUIET)
    if how == "refused":
        card = bolt(client, game)
        nobody = "00000000-0000-0000-0000-000000000000"
        act(client, game, "actions/cast", "alice", card_id=card, targets=[nobody])
    else:
        passing(client, game, "DELETE", "/run")
    assert store.get_seat_run(game, "alice").run["keep_next"] is None


def test_our_own_action_ends_our_run(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    card = bolt(client, game)
    passing(client, game, "PUT", on_stack=False, **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    client.post(
        f"/api/games/{game}/actions/pass-priority",
        params={"uid": uid(game, "bob")},
        json={"player": "bob"},
    )
    act(client, game, "actions/cast", "alice", card_id=card, targets=["bob"])
    view = passing(client, game)
    assert view["run"] is None and view["stopped_because"] == "you took an action"
    assert server_passes(game) == 0


def test_stop_before_our_own_spell_beats_the_owed_pass(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    card = bolt(client, game)
    passing(client, game, "PUT", keep_priority=False, **QUIET)
    client.post(
        f"/api/games/{game}/actions/cast",
        params={"uid": uid(game)},
        json={"player": "alice", "card_id": card, "targets": ["bob"]},
    )
    passing(client, game, "PUT", stop_before=state(client, game)["stack"][0]["id"])
    assert server_passes(game) == 0
    assert store.get_seat_run(game, "alice").run["owed"] == []


def test_a_row_that_moved_nothing_does_not_refuse_a_pass(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    seq = passing(client, game, "PUT", **QUIET)["seq"]
    store.append_record(game, {"action": "plan_declared", "detail": {"player": "bob"}})
    assert act(client, game, "actions/pass-priority", "alice", expected_seq=seq)["allowed"]


@pytest.mark.parametrize("path", ["actions/activate", "actions/undo"])
def test_no_command_lands_between_the_decision_and_the_pass(
    client: TestClient, game: str, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fails without the passing lock: the command would be done before the pass."""
    force_turn_position(game, Step.UPKEEP, "alice")
    add_card(client, game, "Mountain", "alice", "battlefield")
    add_card(client, game, "Mountain", "alice", "battlefield")
    lands = [c["id"] for c in state(client, game)["battlefield"]]
    passing(client, game, "PUT", **QUIET)
    act(client, game, "actions/activate", "alice", card_id=lands[0], ability_index=0)
    client.post(
        f"/api/games/{game}/passing/run", params={"uid": uid(game)}, json={"until": "my_turn"}
    )
    body = {"player": "alice"}
    if path == "actions/activate":
        body |= {"card_id": lands[1], "ability_index": 0}
    command = threading.Thread(
        target=client.post,
        args=(f"/api/games/{game}/{path}",),
        kwargs={"params": {"uid": uid(game)}, "json": body},
    )
    landed_first: list[bool] = []
    real = seat_runs.driver._pass

    def command_arrives_first(key: tuple[str, str], holder: str) -> bool:
        command.start()
        command.join(timeout=1)
        landed_first.append(not command.is_alive())
        return real(key, holder)

    monkeypatch.setattr(seat_runs.driver, "_pass", command_arrives_first)
    seat_runs.driver.step(game, "alice")
    command.join()
    assert landed_first == [False]
    assert server_passes(game) == 1


def test_a_left_over_stop_does_not_end_a_later_run(client: TestClient, game: str) -> None:
    libraries(client, game)
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    path, mine = f"/api/games/{game}/passing/run", {"uid": uid(game)}
    client.post(path, params=mine, json={"until": "step", "step": "draw"})
    client.post(path, params=mine, json={"until": "end_of_turn"})
    seat_runs.driver.drain()
    bob_passes(client, game)
    view = passing(client, game)
    assert state(client, game)["step"] == "precombat_main"
    assert view["stopped_because"] is None and view["one_time_stops"] == []


def test_our_own_refused_click_ends_our_run(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    card = bolt(client, game)
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    act(client, game, "actions/cast", "alice", card_id=card, targets=["bob"])
    view = passing(client, game)
    assert view["run"] is None and view["stopped_because"] == "you took an action"


def test_a_wrong_tap_is_not_passed_away_by_a_restart(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    add_card(client, game, "Steam Vents", "alice", "battlefield")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    passing(client, game, "PUT", stops={})
    bob_passes(client, game)
    land = find(state(client, game)["battlefield"], "Steam Vents")["id"]
    act(client, game, "actions/activate", "alice", card_id=land, ability_index=0, color="U")
    restarted = seat_runs.Driver()
    monkeypatch.setattr(seat_runs, "driver", restarted)
    restarted.load()
    restarted.drain()
    assert server_passes(game) == 0


def test_stop_before_is_the_wanted_state_not_a_toggle(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    for _ in range(2):
        view = passing(client, game, "PUT", stop_before="obj", stop_before_on=True, **QUIET)
    assert [s["object_id"] for s in view["one_time_stops"]] == ["obj"]
    off = passing(client, game, "PUT", stop_before="obj", stop_before_on=False)
    assert off["one_time_stops"] == []


def test_until_end_of_turn_stops_in_the_opponents_end_step(client: TestClient, game: str) -> None:
    libraries(client, game)
    force_turn_position(game, Step.POSTCOMBAT_MAIN, "bob")
    passing(client, game, "PUT", stops={}, skip_idle_stops=True, auto_pass_nothing=False)
    bob_passes(client, game)
    passing(client, game, "POST", "/run", until="end_of_turn")
    bob_passes(client, game)
    # the idle pass, on again, must not carry the seat on from where the run left it
    view = passing(client, game, "PUT", auto_pass_nothing=True)
    assert view["stopped_because"] == "stop at their end step" and view["run"] is None
    passed = server_passes(game)
    seat_runs.driver.drain()
    board = state(client, game)
    assert (board["step"], board["active_player"], board["priority_holder"]) == (
        "end_step",
        "bob",
        "alice",
    )
    assert server_passes(game) == passed

    passing(client, game, "POST", "/run", until="end_of_turn")
    assert passing(client, game)["stopped_because"] == "the turn has ended"
    assert state(client, game)["active_player"] == "alice"


def test_a_run_asked_on_an_old_board_is_refused(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "bob")
    seen = passing(client, game, "PUT", **QUIET)["seq"]
    card = bolt(client, game, "bob")
    act(client, game, "actions/cast", "bob", card_id=card, targets=["alice"])
    old = client.post(
        f"/api/games/{game}/passing/run",
        params={"uid": uid(game)},
        json={"until": "something", "expected_seq": seen},
    )
    assert old.status_code == 409, old.text
    assert passing(client, game)["run"] is None and server_passes(game) == 0


@pytest.mark.parametrize(
    ("stops", "skip_idle", "stopped"),
    [
        ({}, False, ("your turn", "upkeep")),
        ({"precombat_main": "mine"}, True, ("stop at your precombat main", "precombat_main")),
    ],
)
def test_a_run_never_plays_a_turn_of_ours_away(
    client: TestClient,
    game: str,
    stops: dict[str, str],
    skip_idle: bool,
    stopped: tuple[str, str],
) -> None:
    libraries(client, game)
    force_turn_position(game, Step.END_STEP, "bob")
    passing(client, game, "PUT", stops=stops, skip_idle_stops=skip_idle, auto_pass_nothing=False)
    bob_passes(client, game)
    passing(client, game, "POST", "/run", until="something")
    for _ in range(20):
        view = passing(client, game)
        if view["run"] is None:
            break
        bob_passes(client, game)
    board = state(client, game)
    assert (view["stopped_because"], board["step"]) == stopped
    assert board["active_player"] == "alice"


@pytest.mark.parametrize("until", ["something", "yield_turn"])
def test_a_run_stops_for_a_haste_creature_to_attack(
    client: TestClient, game: str, until: str
) -> None:
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    add_card(client, game, "Mountain", "alice", "battlefield")
    add_card(client, game, "Monastery Swiftspear", "alice", "hand")
    passing(client, game, "PUT", **QUIET)
    act(client, game, "actions/cast", "alice", card="Monastery Swiftspear")
    passing(client, game, "POST", "/run", until=until)
    for _ in range(4):
        if state(client, game)["pending_decision"] is None:
            bob_passes(client, game)
    board = state(client, game)
    assert board["pending_decision"]["kind"] == "declare_attackers", board["step"]
    assert board["combat"]["attacks"] == []
    assert passing(client, game)["stopped_because"] == "a decision is pending"
