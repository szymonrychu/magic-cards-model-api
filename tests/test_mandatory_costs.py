"""A cost that names objects: the affordances say which of the seat's cards can
pay it, and the request takes the choice."""

from __future__ import annotations

from typing import Any

import pytest
from conftest import _ADMIN_KEYS, add_card, find, state
from fastapi.testclient import TestClient

from magic_cards_model_api.store import store

LANDS = ["Mountain", "Island", "Swamp", "Forest", "Plains"] * 2


def board(client: TestClient, game: str, *zoned: tuple[str, str]) -> dict[str, Any]:
    for name in LANDS:
        add_card(client, game, name, "alice", "battlefield")
    for name, zone in zoned:
        add_card(client, game, name, "alice", zone)
    return state(client, game)


def costs(
    client: TestClient, game: str, card_id: str, uid: str | None = None, **query: Any
) -> list:
    response = client.get(
        f"/api/games/{game}/affordances/{card_id}",
        params={"player": "alice", "uid": uid or _ADMIN_KEYS[game], **query},
    )
    assert response.status_code == 200, response.text
    return response.json().get("mandatory_costs", [])


def chosen(entry: dict[str, Any]) -> list[str]:
    return [candidate["id"] for candidate in entry["candidates"]][: entry["minimum"]]


@pytest.mark.parametrize(
    ("spell", "others", "kind", "key", "extra"),
    [
        ("Fling", [("Grizzly Bears", "battlefield")], "sacrifice", "sacrificing", {}),
        ("Cathartic Reunion", [("Shock", "hand")] * 2, "discard", "discarding", {}),
        ("Abhorrent Oculus", [("Shock", "graveyard")] * 6, "exile", "exiling", {}),
        ("Swallow Whole", [("Grizzly Bears", "battlefield")], "tap", "tapping", {}),
        (
            "Champion of the Clachan",
            [("Champion of the Clachan", "hand")],
            "behold",
            "beholding",
            {},
        ),
        ("Living Destiny", [("Grizzly Bears", "hand")], "reveal", "revealing", {}),
        (
            "Soul Immolation",
            [("Grizzly Bears", "battlefield")],
            "blight",
            "optional_costs",
            {"x_value": 1},
        ),
        ("Bayou Groff", [("Grizzly Bears", "battlefield")], "sacrifice", "sacrificing", {}),
    ],
)
def test_a_spells_mandatory_cost_is_offered_and_paid(client, game, spell, others, kind, key, extra):
    before = board(client, game, (spell, "hand"), *others)
    card = find(before["hands"]["alice"], spell)

    [entry] = costs(client, game, card["id"], **extra)
    assert (entry["kind"], entry["key"]) == (kind, key)
    assert card["id"] not in [candidate["id"] for candidate in entry["candidates"]]
    # "sacrifice a creature or pay {3}": naming nothing pays the mana.
    assert entry.get("or_pay") == ("{3}" if spell == "Bayou Groff" else None)

    named = chosen(entry)
    paid = [{"keyword": "Blight", "choosing": named}] if key == "optional_costs" else named
    body = {"player": "alice", "card_id": card["id"], key: paid, "dry_run": True, **extra}
    if spell == "Swallow Whole":
        untapped = find(before["battlefield"], "Grizzly Bears")
        add_card(client, game, "Savannah Lions", "bob", "battlefield", tapped=True)
        body["targets"] = [find(state(client, game)["battlefield"], "Savannah Lions")["id"]]
        assert named == [untapped["id"]]
    answer = client.post(f"/api/games/{game}/actions/cast", json=body).json()
    assert answer["allowed"] is True, answer


@pytest.mark.parametrize(
    ("source", "zone", "others", "index", "kind", "key"),
    [
        (
            "Goblin Bombardment",
            "battlefield",
            [("Grizzly Bears", "battlefield")],
            0,
            "sacrifice",
            "sacrificing",
        ),
        (
            "Persistent Petitioners",
            "battlefield",
            [("Persistent Petitioners", "battlefield")] * 3,
            1,
            "tap",
            "tapping",
        ),
        (
            "Scrapheap Scrounger",
            "graveyard",
            [("Grizzly Bears", "graveyard")],
            0,
            "exile",
            "exiling",
        ),
    ],
)
def test_an_abilitys_cost_is_offered_and_paid(client, game, source, zone, others, index, kind, key):
    before = board(client, game, (source, zone), *others)
    pool = before["battlefield"] if zone == "battlefield" else before["graveyards"]["alice"]
    card = find(pool, source)

    [entry] = costs(client, game, card["id"], ability_index=index)
    assert (entry["kind"], entry["key"]) == (kind, key)

    answer = client.post(
        f"/api/games/{game}/actions/activate",
        json={
            "player": "alice",
            "card_id": card["id"],
            "ability_index": index,
            "targets": ["bob"],
            key: chosen(entry),
        },
    ).json()
    assert answer["allowed"] is True, answer


def test_a_cost_the_engine_asks_about_lists_its_candidates_without_a_key(client, game):
    before = board(client, game, ("Tameshi, Reality Architect", "battlefield"))
    card = find(before["battlefield"], "Tameshi, Reality Architect")

    [entry] = costs(client, game, card["id"], ability_index=0, x_value=0)
    assert (entry["kind"], entry["key"], len(entry["candidates"])) == ("return_to_hand", None, 10)


def test_the_candidates_are_never_named_to_the_other_seat(client, game):
    before = board(client, game, ("Cathartic Reunion", "battlefield"), ("Shock", "hand"))
    card = find(before["battlefield"], "Cathartic Reunion")
    seats = {player: uid for uid, player in store.seat_uids(game).items()}

    assert costs(client, game, card["id"], uid=seats["alice"])
    assert costs(client, game, card["id"], uid=seats["bob"]) == []


def test_a_source_its_own_tap_symbol_taps_is_not_offered_for_the_tap_cost(client, game):
    before = board(client, game, ("Gene Pollinator", "battlefield"))
    card = find(before["battlefield"], "Gene Pollinator")

    [entry] = costs(client, game, card["id"], ability_index=0)
    assert card["id"] not in [candidate["id"] for candidate in entry["candidates"]]


def test_a_cost_from_a_graveyard_offers_every_graveyard(client, game):
    board(client, game, ("Thelon of Havenwood", "battlefield"))
    add_card(client, game, "Mold Shambler", "bob", "graveyard")
    card = find(state(client, game)["battlefield"], "Thelon of Havenwood")

    [entry] = costs(client, game, card["id"], ability_index=0)
    assert [candidate["name"] for candidate in entry["candidates"]] == ["Mold Shambler"]


def test_an_x_count_stays_marked_once_x_is_sent(client, game):
    before = board(client, game, ("Nahiri's Wrath", "hand"), ("Shock", "hand"))
    card = find(before["hands"]["alice"], "Nahiri's Wrath")

    [entry] = costs(client, game, card["id"], x_value=1)
    assert (entry["count_is_x"], entry["minimum"], entry["maximum"]) == (True, 1, 1)


def test_a_discard_of_mana_value_x_offers_only_that_mana_value(client, game):
    before = board(
        client,
        game,
        ("Kozilek, the Great Distortion", "battlefield"),
        ("Shock", "hand"),
        ("Grizzly Bears", "hand"),
    )
    card = find(before["battlefield"], "Kozilek, the Great Distortion")

    [entry] = costs(client, game, card["id"], ability_index=0, x_value=1)
    assert [candidate["name"] for candidate in entry["candidates"]] == ["Shock"]
    assert entry["count_is_x"] is False
