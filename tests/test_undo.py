"""Taking back a mana ability and cancelling an unfinished cast, through the
real routes."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from conftest import add_card, find, state
from fastapi.testclient import TestClient

from magic_cards_model_api import scryfall
from magic_cards_model_api import undo as undo_runs
from magic_cards_model_api.store import store


def raw(name: str, type_line: str, text: str, **extra: Any) -> dict[str, Any]:
    n = sum(map(ord, name))
    return {
        "id": f"ffffffff-0000-0000-0001-{n:012d}",
        "oracle_id": f"ffffffff-0000-0000-0002-{n:012d}",
        "name": name,
        "type_line": type_line,
        "mana_cost": "",
        "cmc": 0.0,
        "oracle_text": text,
        "colors": [],
        "color_identity": [],
        "keywords": [],
        "layout": "normal",
        "legalities": {"standard": "legal", "pioneer": "legal", "modern": "legal"},
        "rarity": "common",
        "set": "tst",
        **extra,
    }


WATCHER = {"mana_cost": "{1}", "cmc": 1.0, "power": "1", "toughness": "1"}
CARDS = {
    card["name"]: card
    for card in (
        raw(
            "Test Treasure",
            "Artifact — Treasure",
            "{T}, Sacrifice this artifact: Add one mana of any color.",
        ),
        raw(
            "Test Brass",
            "Land",
            "Whenever this land becomes tapped, it deals 1 damage to you.\n"
            "{T}: Add one mana of any color.",
        ),
        raw(
            "Test Rites",
            "Instant",
            "As an additional cost to cast this spell, sacrifice a creature.\nYou gain 3 life.",
            mana_cost="{B}",
            cmc=1.0,
        ),
        raw(
            "Test Rest",
            "Enchantment",
            "If a card or token would be put into a graveyard from anywhere, exile it instead.",
        ),
        raw(
            "Test Phoenix",
            "Creature — Phoenix",
            "If this creature would die, return it to its owner's hand instead.",
            **WATCHER,
        ),
        raw("Test Signet", "Artifact", "{1}, {T}: Add {G}{W}."),
        raw(
            "Test Healer",
            "Creature — Cleric",
            "Whenever you cast an instant or sorcery spell, you gain 1 life.",
            **WATCHER,
        ),
        raw(
            "Test Leech",
            "Creature — Horror",
            "Whenever you cast an instant or sorcery spell, each opponent loses 1 life.",
            **WATCHER,
        ),
    )
}


@pytest.fixture(autouse=True)
def test_cards(monkeypatch: pytest.MonkeyPatch) -> None:
    real = scryfall.fetch_card
    monkeypatch.setattr(scryfall, "fetch_card", lambda name: CARDS.get(name) or real(name))


def uid(game_id: str, name: str) -> str:
    return next(u for u, seat in store.seat_uids(game_id).items() if seat == name)


def put(client: TestClient, game: str, *names: str) -> dict[str, str]:
    ids = {}
    for name in names:
        add_card(client, game, name, "alice", "battlefield")
    for card in state(client, game)["battlefield"]:
        ids[card["name"]] = card["id"]
    if "Elvish Mystic" in ids:
        client.patch(
            f"/api/games/{game}/cards/{ids['Elvish Mystic']}", json={"summoning_sick": False}
        )
    return ids


def activate(client: TestClient, game: str, card: str, **extra: Any) -> None:
    body = {"player": "alice", "card_id": card, "ability_index": 0, **extra}
    answer = client.post(f"/api/games/{game}/actions/activate", json=body).json()
    assert answer["allowed"] is True, answer


def undo(client: TestClient, game: str, card: str | None = None) -> dict[str, Any]:
    body = {"player": "alice", **({"card_id": card} if card else {})}
    answer = client.post(
        f"/api/games/{game}/actions/undo", params={"uid": uid(game, "alice")}, json=body
    )
    return answer.json()


def offer(client: TestClient, game: str, name: str = "alice") -> dict[str, Any] | None:
    return (state(client, game, uid=uid(game, name)).get("undo") or {}).get(name)


def board(client: TestClient, game: str) -> dict[str, Any]:
    view = state(client, game, uid=uid(game, "alice"))
    view.pop("undo", None)
    return view


def test_any_tap_of_the_run_comes_back_out(client, game) -> None:
    names = ("Forest", "Nurturing Peatland", "Elvish Mystic")
    ids = put(client, game, *names)
    colours = {"Nurturing Peatland": {"color": "B"}}

    def tap(*taps: str) -> None:
        for name in taps:
            activate(client, game, ids[name], **colours.get(name, {}))

    clean = board(client, game)
    for skipped in names:
        tap(*names)
        assert offer(client, game)["permanents"] == sorted(ids.values())
        assert undo(client, game, ids[skipped])["allowed"] is True
        after = board(client, game)
        rest = [name for name in names if name != skipped]
        assert offer(client, game)["permanents"] == sorted(ids[name] for name in rest)
        while offer(client, game):
            assert undo(client, game)["allowed"] is True
        assert board(client, game) == clean
        tap(*rest)
        assert after == board(client, game)
        while offer(client, game):
            undo(client, game)

    last = client.get(f"/api/games/{game}/log").json()["log"][-1]
    assert last["action"] == "undo" and last["detail"]["takes_back"], last


def test_a_refused_cast_keeps_the_run_and_the_opponent_is_told_nothing(client, game) -> None:
    ids = put(client, game, "Forest")
    add_card(client, game, "Grizzly Bears", "alice", "hand")
    activate(client, game, ids["Forest"])
    wurm = find(state(client, game, uid=uid(game, "alice"))["hands"]["alice"], "Grizzly Bears")
    refused = client.post(
        f"/api/games/{game}/actions/cast", json={"player": "alice", "card_id": wurm["id"]}
    ).json()
    assert refused["allowed"] is False, refused
    assert "undo" not in state(client, game, uid=uid(game, "bob"))
    assert undo(client, game, ids["Forest"])["allowed"] is True, offer(client, game)


def test_nothing_comes_back_after_a_cast(client, game) -> None:
    ids = put(client, game, "Mountain")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    activate(client, game, ids["Mountain"])
    bolt = find(state(client, game, uid=uid(game, "alice"))["hands"]["alice"], "Lightning Bolt")
    cast = client.post(
        f"/api/games/{game}/actions/cast",
        json={"player": "alice", "card_id": bolt["id"], "targets": ["bob"]},
    ).json()
    assert cast["allowed"] is True, cast
    assert offer(client, game) is None
    assert undo(client, game, ids["Mountain"])["allowed"] is False
    activate(client, game, put(client, game, "Forest")["Forest"])
    client.delete(f"/api/games/{game}", params={"key": store.admin_key(game)})
    assert game not in undo_runs._runs


def test_a_treasure_and_a_triggering_land_end_the_run(client, game) -> None:
    ids = put(client, game, "Forest", "Test Treasure", "Test Brass")
    for name, extra in (("Test Treasure", {"color": "G"}), ("Test Brass", {"color": "G"})):
        activate(client, game, ids["Forest"])
        activate(client, game, ids[name], **extra)
        assert offer(client, game) is None, name
        assert undo(client, game)["allowed"] is False
        client.patch(f"/api/games/{game}/cards/{ids['Forest']}", json={})
        client.post(f"/api/games/{game}/cards/{ids['Forest']}/tap", json={"tapped": False})


def test_a_filter_that_used_the_mana_refuses_cleanly(client, game) -> None:
    ids = put(client, game, "Forest", "Test Signet")
    activate(client, game, ids["Forest"])
    activate(client, game, ids["Test Signet"])
    before = board(client, game)
    assert offer(client, game)["permanents"] == [ids["Test Signet"]]
    answer = undo(client, game, ids["Forest"])
    assert answer["allowed"] is False and "used" in answer["reason"], answer
    assert board(client, game) == before
    assert undo(client, game)["allowed"] is True
    assert offer(client, game)["permanents"] == [ids["Forest"]]


def bolt(client: TestClient, game: str, **body: Any) -> dict[str, Any]:
    hand = state(client, game, uid=uid(game, "alice"))["hands"]["alice"]
    card = find(hand, "Lightning Bolt")["id"]
    card = client.post(
        f"/api/games/{game}/actions/cast", json={"player": "alice", "card_id": card, **body}
    )
    return card.json()


def cancel(client: TestClient, game: str) -> dict[str, Any]:
    return client.post(f"/api/games/{game}/actions/cancel-cast", json={"player": "alice"}).json()


def test_a_cast_that_is_not_finished_is_cancelled(client, game) -> None:
    ids = put(client, game, "Swamp", "Test Rest", "Test Phoenix")
    add_card(client, game, "Test Rites", "alice", "hand")
    activate(client, game, ids["Swamp"])
    before = board(client, game)
    paused = client.post(
        f"/api/games/{game}/actions/cast",
        json={"player": "alice", "card": "Test Rites", "sacrificing": [ids["Test Phoenix"]]},
    ).json()
    assert paused["paused"] is True, paused
    assert offer(client, game) == {"player": "alice", "permanents": [], "cancel": True}
    assert offer(client, game, "bob") is None
    assert undo(client, game)["allowed"] is False
    assert cancel(client, game)["allowed"] is True
    assert board(client, game) == before
    assert offer(client, game)["permanents"] == [ids["Swamp"]]
    row = client.get(f"/api/games/{game}/log").json()["log"][-1]
    assert row["action"] == "cancel_cast" and row["detail"]["takes_back"], row


def test_a_cancel_takes_back_only_the_standing_cast(client, game) -> None:
    put(client, game, "Swamp", "Swamp", "Test Rest", "Test Phoenix", "Test Phoenix")
    swamps = [c["id"] for c in state(client, game)["battlefield"] if c["name"] == "Swamp"]
    for _ in range(2):
        add_card(client, game, "Test Rites", "alice", "hand")

    # Both taps first: an action between the casts would end the walk back by itself.
    for swamp in swamps:
        activate(client, game, swamp)

    def cast() -> None:
        body = {"player": "alice", "card": "Test Rites"}
        body["sacrificing"] = [put(client, game)["Test Phoenix"]]
        assert client.post(f"/api/games/{game}/actions/cast", json=body).json()["paused"] is True

    cast()
    answer = client.post(
        f"/api/games/{game}/decide",
        params={"uid": uid(game, "alice")},
        json={"player": "alice", "choice": "Test Rest"},
    )
    assert answer.json()["accepted"] is True, answer.text
    cast()

    assert cancel(client, game)["allowed"] is True

    *_, asked, cancelled = client.get(f"/api/games/{game}/log").json()["log"]
    assert cancelled["detail"]["takes_back"] == [asked["seq"]]


def test_a_cancelled_cast_adds_no_events(client, game) -> None:
    put(client, game, "Swamp", "Test Rest", "Test Phoenix")
    add_card(client, game, "Test Rites", "alice", "hand")
    activate(client, game, put(client, game)["Swamp"])
    body = {"player": "alice", "card": "Test Rites"}
    body["sacrificing"] = [put(client, game)["Test Phoenix"]]
    assert client.post(f"/api/games/{game}/actions/cast", json=body).json()["paused"] is True
    asked = store.events_since(game, 0, 100)[-1]
    assert asked.payload["type"] == "question"

    assert cancel(client, game)["allowed"] is True

    assert store.max_event_number(game) == asked.number


def test_an_answer_that_loses_to_a_cancel_casts_nothing(client, game, monkeypatch) -> None:
    ids = put(client, game, "Swamp", "Test Rest", "Test Phoenix")
    add_card(client, game, "Test Rites", "alice", "hand")
    activate(client, game, ids["Swamp"])
    body = {"player": "alice", "card": "Test Rites", "sacrificing": [ids["Test Phoenix"]]}
    paused = client.post(f"/api/games/{game}/actions/cast", json=body).json()
    assert paused["paused"] is True, paused
    app_module = sys.modules["magic_cards_model_api.app"]
    resume = app_module._resume

    def cancel_first(*args: Any, **kwargs: Any) -> Any:
        assert cancel(client, game)["allowed"] is True
        return resume(*args, **kwargs)

    monkeypatch.setattr(app_module, "_resume", cancel_first)
    answer = client.post(
        f"/api/games/{game}/decide",
        params={"uid": uid(game, "alice")},
        json={"player": "alice", "choice": "Test Rest"},
    )
    assert answer.json()["accepted"] is False, answer.text
    assert state(client, game)["stack"] == []


def test_a_cast_spell_is_not_cancelled(client, game) -> None:
    ids = put(client, game, "Mountain", "Test Healer", "Test Leech")
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    activate(client, game, ids["Mountain"])
    cast = bolt(client, game, targets=["bob"])
    # The spell is cast; its caster is still ordering the two triggers.
    assert cast["paused"] is True, cast
    assert cast["pending_decision"]["kind"] != "choose_targets", cast
    assert offer(client, game) is None
    refused = cancel(client, game)
    assert refused["allowed"] is False and "already cast" in refused["reason"], refused
    assert state(client, game)["pending_decision"] is not None


@pytest.mark.parametrize("ending", ["win", "concede", "deletion"])
def test_nothing_is_taken_back_once_the_game_is_over(client, game, ending) -> None:
    ids = put(client, game, "Swamp")
    activate(client, game, ids["Swamp"])
    assert offer(client, game)["permanents"] == [ids["Swamp"]]
    alice = uid(game, "alice")
    if ending == "win":
        client.patch(f"/api/games/{game}/players/bob", json={"life": 0})
        assert client.post(f"/api/games/{game}/state-based-actions").json()["winner"] == "alice"
    elif ending == "concede":
        body = {"player": "bob"}
        assert client.post(f"/api/games/{game}/actions/concede", json=body).status_code == 200
    else:
        assert client.delete(f"/api/games/{game}", params={"uid": alice}).status_code == 200
    for action in ("undo", "cancel-cast"):
        answer = client.post(
            f"/api/games/{game}/actions/{action}", params={"uid": alice}, json={"player": "alice"}
        )
        assert answer.status_code == (404 if ending == "deletion" else 409), answer.text


def test_a_cancelled_cast_takes_its_keep_next_with_it(client, game) -> None:
    ids = put(client, game, "Swamp", "Test Rest", "Test Phoenix")
    add_card(client, game, "Test Rites", "alice", "hand")
    client.put(
        f"/api/games/{game}/passing",
        params={"uid": uid(game, "alice")},
        json={"keep_next": False},
    )
    activate(client, game, ids["Swamp"])
    paused = client.post(
        f"/api/games/{game}/actions/cast",
        json={"player": "alice", "card": "Test Rites", "sacrificing": [ids["Test Phoenix"]]},
    ).json()
    assert paused["paused"] is True, paused
    assert cancel(client, game)["allowed"] is True
    assert store.get_seat_run(game, "alice").run["keep_next"] is None
