"""The facts the game view adds for the new web UI, and who may see them."""

from __future__ import annotations

from conftest import force_turn_position
from magic_cards_model.machines.turn import DayNight, Step
from magic_cards_model.models import Card, CardState, Zone
from magic_cards_model.models.card_state import (
    Choice,
    ChoiceKind,
    FaceDownCharacteristics,
    TargetRef,
)
from test_action_answer_size import stage_card

from magic_cards_model_api import assets, revision, scryfall, serialize
from magic_cards_model_api.decisions import PendingDecision
from magic_cards_model_api.schemas import PendingDecisionView
from magic_cards_model_api.store import store


def view(client, game, uid, **params):
    response = client.get(f"/api/games/{game}", params={"uid": uid, **params})
    assert response.status_code == 200, response.text
    return response.json()


def uids(client, game):
    return {name: uid for uid, name in store.seat_uids(game).items()}


def permanent(game, name):
    return next(c for c in store.get(game).battlefield if c.name == name)


def test_a_phased_out_permanent_is_shown_to_both_seats(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    live = store.get(game)
    live.phase_out(permanent(game, "Grizzly Bears"))
    for uid in uids(client, game).values():
        seen = view(client, game, uid)
        assert seen["battlefield"] == []
        assert [(c["name"], c["controller"]) for c in seen["phased_out"]] == [
            ("Grizzly Bears", "alice")
        ]


def test_a_face_down_phased_out_permanent_stays_nameless_to_the_other_seat(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    state = permanent(game, "Grizzly Bears")
    state.face_up = False
    state.face_down_characteristics = FaceDownCharacteristics()
    store.get(game).phase_out(state)
    hidden = view(client, game, uids(client, game)["bob"])["phased_out"][0]
    assert hidden["card_name"] is None and "Grizzly" not in str(hidden)


def test_marks_and_permanent_facts(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    state = permanent(game, "Grizzly Bears")
    state.monstrous = True
    state.goaded_by = ["bob"]
    live = store.get(game)
    live.monarch = "alice"
    live.day_night = DayNight.NIGHT
    live.player("alice").speed = 2
    seen = view(client, game, uids(client, game)["bob"])
    assert seen["battlefield"][0]["status"] == {"monstrous": True, "goaded_by": ["bob"]}
    alice, bob = seen["players"]
    assert alice["marks"] == {"monarch": True, "speed": 2}
    assert alice["starting_life"] == 20
    assert "marks" not in bob
    assert seen["marks"] == {"day_night": "night"}


def test_the_decklist_reaches_its_own_seat_only(client, game):
    store.register_decklists(game, {"alice": "4 Shock", "bob": "4 Opt"})
    seats = uids(client, game)
    assert view(client, game, seats["alice"], include="decklist")["decklists"] == {
        "alice": "4 Shock"
    }
    assert view(client, game, None, include="decklist")["decklists"] == {}


def test_playable_names_the_hand_only_while_the_seat_may_act(client, game):
    stage_card(game, "Lightning Bolt", "alice", "hand")
    stage_card(game, "Mountain", "alice", "battlefield")
    stage_card(game, "Lightning Bolt", "bob", "hand")
    stage_card(game, "Mountain", "bob", "battlefield")
    force_turn_position(game, Step.PRECOMBAT_MAIN, "alice")
    seats = uids(client, game)
    bolt = str(store.get(game).player("alice").hand[0].id)

    def playable(name):
        response = client.get(
            f"/api/games/{game}/playable", params={"player": name, "uid": seats[name]}
        )
        assert response.status_code == 200, response.text
        return response.json()["playable"]

    assert "cast" in playable("alice")[bolt]
    assert playable("bob") == {}
    refused = client.get(
        f"/api/games/{game}/playable", params={"player": "alice", "uid": seats["bob"]}
    )
    assert refused.status_code == 400


def test_the_response_models_keep_the_player_list_quality_and_prepared(client, game):
    pending = PendingDecision(
        player="alice",
        kind="choose_players",
        prompt="Choose",
        source=None,
        amount=1,
        cards=(),
        players=("alice", "bob"),
        quality="color",
    )
    seen = PendingDecisionView.model_validate(pending.to_view())
    assert (seen.players, seen.quality) == (["alice", "bob"], "color")
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    permanent(game, "Grizzly Bears").prepared = True
    assert view(client, game, uids(client, game)["bob"])["battlefield"][0]["prepared"] is True


def test_a_token_without_a_local_picture_is_looked_up_when_the_browser_asks(
    client, monkeypatch, tmp_path
):
    monkeypatch.setattr(scryfall, "cache_dir", lambda: tmp_path)
    printing = {"image_uris": {"large": "https://cards.scryfall.io/large/t.jpg"}}
    monkeypatch.setattr(scryfall, "_get", lambda path, params: {"data": [printing]})
    monkeypatch.setattr(scryfall, "fetch_asset_bytes", lambda url: b"art")
    links = assets.token_image_links("Nosuchling", ["R"], "1", "1")
    response = client.get(links["normal"].replace("size=normal", "size=large"))
    assert (response.status_code, response.content) == (200, b"art")


def test_the_controller_still_sees_their_face_down_permanent_while_it_is_phased_out(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    state = permanent(game, "Grizzly Bears")
    state.face_up = False
    state.face_down_characteristics = FaceDownCharacteristics()
    state.counters.root["+1/+1"] = 1
    store.get(game).phase_out(state)
    seats = uids(client, game)
    mine = view(client, game, seats["alice"])["phased_out"][0]
    assert (mine["card_name"], mine["power"], mine["toughness"]) == ("Grizzly Bears", 3, 3)
    assert mine["type_line"] == "Creature"
    assert view(client, game, seats["bob"])["phased_out"][0]["card_name"] is None


def test_an_aura_that_phased_out_with_its_host_names_it(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    stage_card(game, "Pacifism", "alice", "battlefield")
    host = permanent(game, "Grizzly Bears")
    permanent(game, "Pacifism").attachment = TargetRef(kind="card", card_id=host.id)
    store.get(game).phase_out(host)
    seen = view(client, game, uids(client, game)["bob"])["phased_out"]
    aura = next(card for card in seen if card["name"] == "Pacifism")
    assert aura["attached_to"]["name"] == "Grizzly Bears"


def test_playable_read_during_a_command_is_not_kept_under_the_new_tag(client, game, monkeypatch):
    seats = uids(client, game)
    read = type(store).get

    def read_then_commit(self, game_id):
        found = read(self, game_id)
        revision.bump(game_id)
        return found

    url = f"/api/games/{game}/playable"
    params = {"player": "alice", "uid": seats["alice"]}
    with monkeypatch.context() as patched:
        patched.setattr(type(store), "get", read_then_commit)
        stale = client.get(url, params=params).headers["etag"]
    assert client.get(url, params=params, headers={"If-None-Match": stale}).status_code == 200


def test_only_a_real_miss_for_a_token_picture_is_remembered(client, monkeypatch, tmp_path):
    monkeypatch.setattr(scryfall, "cache_dir", lambda: tmp_path)
    asked = []

    def answer(error):
        def get(path, params):
            asked.append(params)
            raise error("no")

        monkeypatch.setattr(scryfall, "_get", get)
        url = assets.token_image_links("Nosuchling", [], "*", "*")["normal"]
        return client.get(url).status_code

    assert [answer(scryfall.ScryfallError), answer(scryfall.CardNotFound)] == [502, 404]
    assert answer(scryfall.CardNotFound) == 404
    assert len(asked) == 2


def test_a_mutated_creature_is_no_copy_and_metamorphic_alteration_makes_one(client, game):
    stage_card(game, "Grizzly Bears", "alice", "battlefield")
    stage_card(game, "Savannah Lions", "bob", "battlefield")
    bears, lions = permanent(game, "Grizzly Bears"), permanent(game, "Savannah Lions")
    live = store.get(game)
    other = Card.model_validate(scryfall.fetch_card("Lightning Bolt"))
    live.merge(
        bears,
        CardState(card=other, zone=Zone.STACK, controller="alice", owner="alice"),
        on_top=True,
    )
    assert not serialize._is_copy(live, bears)
    stage_card(game, "Metamorphic Alteration", "alice", "battlefield")
    aura = permanent(game, "Metamorphic Alteration")
    aura.attachment = TargetRef(kind="card", card_id=lions.id)
    aura.choice = Choice(kind=ChoiceKind.OBJECT, value=str(bears.id))
    assert serialize._is_copy(live, lions)
