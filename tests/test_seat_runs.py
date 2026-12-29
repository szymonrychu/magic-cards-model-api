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


def test_two_workers_pass_one_priority_once(client: TestClient, game: str) -> None:
    force_turn_position(game, Step.UPKEEP, "alice")
    passing(client, game, "PUT", **QUIET)
    client.post(
        f"/api/games/{game}/passing/run", params={"uid": uid(game)}, json={"until": "my_turn"}
    )
    workers = [
        threading.Thread(target=seat_runs.driver.step, args=(game, "alice")) for _ in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert server_passes(game) == 1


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


def test_a_seat_reads_only_its_own_passing(client: TestClient, game: str, admin_key: str) -> None:
    passing(client, game, "PUT", **QUIET)
    passing(client, game, "POST", "/run", until="my_turn")
    path = f"/api/games/{game}/passing"
    bobs = client.get(path, params={"uid": uid(game, "bob")}).json()
    assert bobs["active"] is False and bobs["run"] is None and bobs["stopped_because"] is None
    assert client.get(path, params={"key": admin_key}).status_code == 404
