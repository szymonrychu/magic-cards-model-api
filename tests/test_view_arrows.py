"""Where the arrows of a board start and end, and who may follow them."""

from __future__ import annotations

import pytest
from conftest import force_turn_position
from magic_cards_model.machines.combat import Attack
from magic_cards_model.machines.turn import Step
from magic_cards_model.models import CardState, Zone
from magic_cards_model.models.card_state import FaceDownCharacteristics, TargetKind, TargetRef
from test_action_answer_size import stage_card
from test_view_facts import uids, view

from magic_cards_model_api import engine_api
from magic_cards_model_api.store import store


def card(game, name):
    live = store.get(game)
    zones = [*live.shared_zones.values(), *(z for p in live.players for z in p.zones.values())]
    return next(
        c for zone in zones for c in zone if isinstance(c, CardState) and c.card.name == name
    )


def act(client, game, path, **body):
    response = client.post(
        f"/api/games/{game}/actions/{path}",
        params={"uid": uids(client, game)["alice"]},
        json={"player": "alice", **body},
    )
    assert response.status_code == 200, response.text
    assert response.json()["allowed"], response.text


def move(game, name, zone, *, face_up=True):
    state = card(game, name)
    engine_api.move_card(store.get(game), state, zone, state.owner, None, None, None, None)
    if not face_up:
        state.face_up = False
        state.face_down_characteristics = FaceDownCharacteristics()


def shock(client, game, target):
    stage_card(game, "Shock", "alice", "hand")
    stage_card(game, "Mountain", "alice", "battlefield")
    act(client, game, "cast", card_id=str(card(game, "Shock").id), targets=[target])


def fanatic_ability(client, game):
    stage_card(game, "Mogg Fanatic", "alice", "battlefield")
    stage_card(game, "Grizzly Bears", "bob", "battlefield")
    source = str(card(game, "Mogg Fanatic").id)
    bears = str(card(game, "Grizzly Bears").id)
    act(client, game, "activate", card_id=source, ability_index=0, targets=[bears])
    return source, bears


def test_a_board_says_sources_targets_and_blocks(client, game):
    stage_card(game, "Grizzly Bears", "alice", "graveyard")
    stage_card(game, "Raise Dead", "alice", "hand")
    stage_card(game, "Swamp", "alice", "battlefield")
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    dead_bears = str(card(game, "Grizzly Bears").id)
    act(client, game, "cast", card_id=str(card(game, "Raise Dead").id), targets=[dead_bears])
    stage_card(game, "Hill Giant", "bob", "battlefield")
    giant = str(card(game, "Hill Giant").id)
    shock(client, game, giant)
    stage_card(game, "Mogg Fanatic", "alice", "battlefield")
    fanatic = str(card(game, "Mogg Fanatic").id)
    act(client, game, "activate", card_id=fanatic, ability_index=0, targets=["bob"])
    move(game, "Hill Giant", Zone.GRAVEYARD)
    stage_card(game, "Elvish Mystic", "alice", "battlefield")
    store.get(game).combat.attacks = [
        Attack(
            attacker_id=card(game, "Elvish Mystic").id,
            defender=TargetRef(kind=TargetKind.PLAYER, username="bob"),
            blocked=True,
        )
    ]

    seen = view(client, game, uids(client, game)["bob"])

    ability, bolt, raise_dead = seen["stack"]
    assert ability["source"] == {"id": fanatic, "name": "Mogg Fanatic", "zone": "graveyard"}
    assert ability["activation"] == "activated"
    assert ability["target_states"] == [{"zone": None, "owner": None, "legal": True}]
    assert [(r["zone"], r["owner"], r["legal"]) for r in bolt["target_states"]] == [
        ("graveyard", "bob", False)
    ]
    assert [(r["zone"], r["owner"], r["legal"]) for r in raise_dead["target_states"]] == [
        ("graveyard", "alice", True)
    ]
    assert seen["combat"]["attacks"][0]["blockers"] == []
    assert seen["combat"]["attack_states"] == [{"blocked": True, "defender_kind": "player"}]


@pytest.mark.parametrize(
    ("zone", "face_up"), [(Zone.HAND, True), (Zone.LIBRARY, True), (Zone.EXILE, False)]
)
def test_a_target_and_a_source_in_a_hidden_zone_give_nothing_away(client, game, zone, face_up):
    source, bears = fanatic_ability(client, game)
    move(game, "Grizzly Bears", zone, face_up=face_up)
    move(game, "Mogg Fanatic", zone, face_up=face_up)
    seats = uids(client, game)
    if zone is Zone.HAND:
        # Both players watched it go to the hand, so the engine lets both know it.
        watched = view(client, game, seats["alice"])["stack"][0]
        assert watched["target_states"][0]["zone"] == "hand"
        assert watched["targets"] == ["Grizzly Bears"]
        store.get(game).known_carries = []
    # Each seat may know its own card in hand, and nobody a library or a face-down exile.
    knows = {"alice": set(), "bob": set(), None: set()}
    if zone is Zone.HAND:
        knows = {"alice": {"source"}, "bob": {"target"}, None: set()}

    for seat, known in knows.items():
        ability = view(client, game, seats.get(seat))["stack"][0]
        state, ref = ability["target_states"][0], ability["target_refs"][0]
        if "target" in known:
            assert (state["zone"], ref["id"], ref["name"]) == (zone.value, bears, "Grizzly Bears")
        else:
            assert (state["zone"], state["owner"], ref["name"]) == (None, None, "a hidden card")
            assert bears not in str(ability)
            assert ability["targets"] == ["a hidden card"]
        expected = (source, zone.value) if "source" in known else (None, None)
        assert (ability["source"]["id"], ability["source"]["zone"]) == expected
        assert "lookers" not in str(ability)


def test_a_target_nothing_can_name_is_not_shown_as_an_id(client, game):
    _, bears = fanatic_ability(client, game)
    store.get(game).battlefield.remove(card(game, "Grizzly Bears"))

    shown = view(client, game, uids(client, game)["bob"])["stack"][0]
    state = shown["target_states"][0]

    assert (shown["target_refs"][0]["name"], state["zone"], state["legal"]) == (
        "an object that is gone",
        None,
        False,
    )


def test_cast_choices_and_modes_show_and_stay_secret_on_a_face_down_spell(client, game):
    stage_card(game, "Shock", "alice", "hand")
    stage_card(game, "Mountain", "alice", "battlefield")
    act(client, game, "cast", card_id=str(card(game, "Shock").id), targets=["bob"])
    live = store.get(game)
    spell = live.stack[-1]
    record = live.cast_record_of(spell)
    live.cast_records[spell.zone_change_stamp] = record.model_copy(
        update={"kicked": 2, "modes": [1]}
    )
    spell.is_copy = True
    seats = uids(client, game)

    shown = view(client, game, seats["bob"])["stack"][0]
    assert (shown["is_copy"], shown["cast_choices"]) == (True, {"kicked": 2})
    assert [mode["number"] for mode in shown["modes"]] == [1]

    spell.face_up = False
    spell.face_down_characteristics = FaceDownCharacteristics()
    hidden = view(client, game, seats["bob"])["stack"][0]
    assert not {"is_copy", "cast_choices", "modes"} & {k for k, v in hidden.items() if v}
