"""The event stream: replaying it lands every card where the board has it, and no
viewer learns a card they could not see when the event happened."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from uuid import uuid4

import pytest
from conftest import add_card, find, force_turn_position, state
from magic_cards_model.machines import Step
from magic_cards_model.machines.combat import Attack
from magic_cards_model.models import Zone
from magic_cards_model.models.card_state import TargetKind, TargetRef
from test_action_answer_size import stage_card
from test_view_arrows import act, card, move, shock
from test_view_facts import view

from magic_cards_model_api import events_api, visibility
from magic_cards_model_api.store import store

ZONES = ("library", "hand", "graveyard", "sideboard")


def read(client, game_id, uid=None, after=0):
    params = {"after": after, "follow": False, **({"uid": uid} if uid else {})}
    response = client.get(f"/api/games/{game_id}/events", params=params)
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line]


def post(client, game_id, route, **body):
    response = client.post(f"/api/games/{game_id}/{route}", json=body)
    assert response.status_code == 200, response.text
    assert response.json().get("allowed") is not False, response.json()
    return response.json()


def seats(client, game_id):
    admin = store.admin_key(game_id)
    return admin, {
        player: client.post(
            f"/api/games/{game_id}/seats", json={"player": player}, params={"key": admin}
        ).json()["uid"]
        for player in ("alice", "bob")
    }


def replay(events):
    """`(zone, player) -> ids` from nothing but the events."""
    places: dict[str, tuple[str, str]] = {}
    for event in events:
        if event["type"] in ("move", "created"):
            places[event["card"]["id"]] = (event["to"]["zone"], event["to"]["player"])
        elif event["type"] == "ceased":
            del places[event["card"]["id"]]
    return Counter((card, *place) for card, place in places.items())


def board_places(view):
    found = Counter()
    for zone, key in (("hand", "hands"), ("graveyard", "graveyards"), ("library", "libraries")):
        for player, cards in view[key].items():
            found.update((card["id"], zone, player) for card in cards)
    for zone in ("battlefield", "stack", "exile"):
        for entry in view[zone]:
            holder = entry.get("controller") or entry["owner"]
            found[(entry["id"], zone, holder)] += 1
    return found


def scripted_game(client, game_id):
    """Both sides play: a land, a creature, a burn spell on it, a scry and a draw."""
    for player, land in (("alice", "Forest"), ("bob", "Mountain")):
        for _ in range(5):
            add_card(client, game_id, land, player, "library")
    add_card(client, game_id, "Forest", "alice", "battlefield")
    add_card(client, game_id, "Mountain", "bob", "battlefield")
    for name in ("Forest", "Grizzly Bears"):
        add_card(client, game_id, name, "alice", "hand")
    add_card(client, game_id, "Lightning Bolt", "bob", "hand")
    force_turn_position(game_id, Step.PRECOMBAT_MAIN, "alice")
    hand = state(client, game_id)["hands"]
    post(
        client,
        game_id,
        "actions/play-land",
        player="alice",
        card_id=find(hand["alice"], "Forest")["id"],
    )
    bears = find(hand["alice"], "Grizzly Bears")["id"]
    post(client, game_id, "actions/cast", player="alice", card_id=bears)
    post(client, game_id, "resolve-top")
    post(client, game_id, "actions/pass-priority", player="alice")
    post(
        client,
        game_id,
        "actions/cast",
        player="bob",
        card_id=hand["bob"][0]["id"],
        targets=[bears],
    )
    post(client, game_id, "resolve-top")
    return bears


def test_a_replay_of_the_events_ends_where_the_board_is(client, game):
    bears = scripted_game(client, game)
    admin, uids = seats(client, game)
    events = read(client, game, admin)

    view = state(client, game)
    assert replay(events) == board_places(view)
    assert [event["number"] for event in events] == list(range(1, len(events) + 1))
    kinds = {event["type"] for event in events}
    assert {"cast", "resolved", "targets", "damage", "tapped", "move"} <= kinds
    assert {
        "type": "damage",
        "amount": 3,
        "combat": False,
        "target": {"card": {"id": bears, "name": "Grizzly Bears"}},
    }.items() <= next(event for event in events if event["type"] == "damage").items()
    # Every viewer gets the same numbers, and a reconnect from any of them misses nothing.
    for uid in (uids["alice"], uids["bob"], None):
        assert [e["number"] for e in read(client, game, uid)] == [e["number"] for e in events]
    for after in (0, 1, len(events) // 2, len(events) - 1, len(events)):
        assert read(client, game, admin, after) == events[after:]


def test_a_card_is_named_only_to_who_saw_it_at_the_time(client, game):
    for _ in range(2):
        add_card(client, game, "Grizzly Bears", "bob", "library")
    admin, uids = seats(client, game)
    start = len(read(client, game, admin))
    top = state(client, game)["libraries"]["bob"][0]["id"]

    def move(card_id, zone, **extra):
        post(client, game, f"cards/{card_id}/move", to_zone=zone, player="bob", **extra)

    def seen(uid, after):
        return [event["card"] for event in read(client, game, uid, after) if "card" in event]

    hidden = [uids["alice"], None]
    named = {"id": top, "name": "Grizzly Bears"}

    move(top, "hand")  # drawn
    assert [seen(uid, start) for uid in hidden] == [[{}], [{}]]
    assert seen(uids["bob"], start) == [named]

    move(top, "battlefield", face_up=False)  # cast face down: the object, not the card
    assert seen(uids["alice"], start + 1) == [{"id": top}]
    assert seen(uids["bob"], start + 1) == [named]

    before = len(read(client, game, admin))
    move(top, "hand")
    move(top, "exile", face_up=False)
    for uid in hidden:
        assert all("name" not in card for card in seen(uid, before))

    before = len(read(client, game, admin))
    move(top, "battlefield", face_up=True)
    assert seen(uids["alice"], before)[0] == named
    # The draw stays nameless however public the card became later.
    assert seen(uids["alice"], start)[0] == {}


def test_a_shuffle_that_gives_cards_back_shows_none_of_them(client, game):
    add_card(client, game, "Grizzly Bears", "bob", "hand")
    admin, uids = seats(client, game)
    before = len(read(client, game, admin))
    card = state(client, game)["hands"]["bob"][0]["id"]
    with store.locked(game) as live:
        kept = next(p for p in live.players if p.username == "bob").hand[0]
        kept.zone_change_stamp = uuid4()

    events = read(client, game, uids["alice"], before)
    assert [(e["from"]["zone"], e["to"]["zone"], e["card"]) for e in events] == [
        ("hand", "library", {}),
        ("library", "hand", {}),
    ]
    assert read(client, game, uids["bob"], before)[0]["card"]["id"] == card


def test_a_question_and_a_board_put_back_are_events(client, game):
    for _ in range(3):
        add_card(client, game, "Island", "alice", "library")
    add_card(client, game, "Island", "alice", "battlefield")
    add_card(client, game, "Preordain", "alice", "hand")
    admin, uids = seats(client, game)
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    spell = state(client, game)["hands"]["alice"][0]["id"]
    with store.locked(game) as live:
        untouched = live.model_copy(deep=True)

    post(client, game, "actions/cast", player="alice", card_id=spell)
    post(client, game, "resolve-top")
    asked = read(client, game, uids["bob"])[-1]
    assert (asked["type"], asked["player"], asked["kind"]) == ("question", "alice", "scry")

    before = len(read(client, game, admin))
    store.clear_paused_command(game)
    store.replace(game, untouched)
    back = read(client, game, uids["bob"], before)
    assert "untapped" in {event["type"] for event in back}
    assert replay(read(client, game, admin)) == board_places(state(client, game))


def test_an_open_stream_sends_what_happens_and_ends_with_the_game(client, game, monkeypatch):
    monkeypatch.setattr(events_api, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(events_api, "KEEPALIVE_SECONDS", 0.02)

    async def follow():
        stream = events_api._stream(game, visibility.ADMIN, 0, True)
        assert await anext(stream) == "\n"
        await asyncio.to_thread(add_card, client, game, "Forest", "alice", "battlefield")
        line = await anext(stream)
        while line == "\n":
            line = await anext(stream)
        await asyncio.to_thread(store.delete, game)
        with pytest.raises(StopAsyncIteration):
            while True:
                await anext(stream)
        return json.loads(line)

    assert asyncio.run(follow())["type"] == "created"


def test_taking_back_a_tap_gives_events_that_lead_to_the_board(client, game):
    add_card(client, game, "Forest", "alice", "battlefield")
    admin, uids = seats(client, game)
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    forest = state(client, game)["battlefield"][0]["id"]
    post(client, game, "actions/activate", player="alice", card_id=forest)
    before = len(read(client, game, admin))

    post(client, game, "actions/undo", player="alice", card_id=forest)

    assert [(e["type"], e["card"]["id"]) for e in read(client, game, uids["bob"], before)] == [
        ("untapped", forest)
    ]


def test_events_and_arrows_name_the_same_objects(client, game):
    stage_card(game, "Grizzly Bears", "alice", "graveyard")
    stage_card(game, "Raise Dead", "alice", "hand")
    stage_card(game, "Swamp", "alice", "battlefield")
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    dead = str(card(game, "Grizzly Bears").id)
    act(client, game, "cast", card_id=str(card(game, "Raise Dead").id), targets=[dead])
    stage_card(game, "Hill Giant", "bob", "battlefield")
    shock(client, game, str(card(game, "Hill Giant").id))
    stage_card(game, "Mogg Fanatic", "alice", "battlefield")
    fanatic = str(card(game, "Mogg Fanatic").id)
    act(client, game, "activate", card_id=fanatic, ability_index=0, targets=["bob"])
    move(game, "Hill Giant", Zone.GRAVEYARD)
    stage_card(game, "Elvish Mystic", "alice", "battlefield")
    stage_card(game, "Savannah Lions", "bob", "battlefield")
    with store.locked(game) as live:
        live.combat.attacks = [
            Attack(
                attacker_id=card(game, "Elvish Mystic").id,
                defender=TargetRef(kind=TargetKind.PLAYER, username="bob"),
                blockers=[card(game, "Savannah Lions").id],
                blocked=True,
            )
        ]
    _, uids = seats(client, game)
    events = read(client, game, uids["bob"])
    seen = view(client, game, uids["bob"])

    def named(ref):
        return ref.get("player") or ref.get("ability") or ref["card"]["id"]

    def subject(event):
        return event["ability"] if "ability" in event else event["card"]["id"]

    put = {subject(e) for e in events if e["type"] in ("cast", "ability")}
    assert put == {item["id"] for item in seen["stack"]}
    assert {
        subject(e): [named(t) for t in e["targets"]] for e in events if e["type"] == "targets"
    } == {item["id"]: [ref["id"] for ref in item["target_refs"]] for item in seen["stack"]}
    ability = next(e for e in events if e["type"] == "ability")
    assert ability["source"]["id"] == seen["stack"][0]["source"]["id"] == fanatic
    attack = next(e for e in events if e["type"] == "attack")
    block = next(e for e in events if e["type"] == "block")
    (shown,) = seen["combat"]["attacks"]
    assert (attack["attacker"]["id"], named(attack["defender"])) == (
        shown["attacker"],
        shown["defender"],
    )
    assert (block["attacker"]["id"], [block["blocker"]["id"]]) == (
        shown["attacker"],
        shown["blockers"],
    )
