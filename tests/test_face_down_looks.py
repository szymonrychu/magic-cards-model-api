"""Who may look at a face-down card is the engine's permission, not ownership."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from magic_cards_model.models import Zone
from sim_claude_kit import RED, row

from magic_cards_model_api import visibility
from magic_cards_model_api.decks_api import boot_decklist_game
from magic_cards_model_api.serialize import snapshot, state_view
from magic_cards_model_api.store import store

UNSEEN = "no card you can see has that id"


@pytest.fixture
def game_id() -> Iterator[str]:
    created, _, _ = boot_decklist_game(
        [("caller", RED, False), ("rival", RED, False)], 1, visibility.SIM_OWNER
    )
    yield created
    store.delete(created)


def _exile_face_down(game_id: str, looker: str | None) -> tuple[str, str]:
    """The top card of the caller's library, as Gonti (with a looker) or Bomat Courier
    (without) leaves it."""
    game = store.get(game_id)
    card = game.player("caller").library[0]
    game.player("caller").library.remove(card)
    card.move_to(Zone.EXILE)
    card.face_up = False
    game.exile.append(card)
    if looker:
        game.look(card, looker)
    store.replace(game_id, game)
    return str(card.id), card.card.name


def _sees(game_id: str, viewer: str, name: str) -> tuple[bool, bool]:
    """Whether `viewer`'s live view and log board name the exiled card."""
    game = store.get(game_id)
    view = visibility.redact_view(state_view(game, game_id), viewer)
    board = visibility.redact_snapshot(snapshot(game), viewer)
    return name in str(view["exile"]), board["exile"] == [name]


def _asked(client: TestClient, game_id: str, player: str, card_id: str) -> str:
    uid = next(u for u, p in store.seat_uids(game_id).items() if p == player)
    return client.get(f"/api/games/{game_id}/affordances/{card_id}", params={"uid": uid}).text


@pytest.mark.parametrize("looker", ["rival", None], ids=["gonti", "bomat-courier"])
def test_the_owner_sees_nothing_without_the_look(
    client: TestClient, game_id: str, looker: str | None
) -> None:
    card_id, name = _exile_face_down(game_id, looker)

    assert _sees(game_id, "caller", name) == (False, False)
    assert UNSEEN in _asked(client, game_id, "caller", card_id)
    unknown = "00000000-0000-4000-8000-000000000000"
    assert UNSEEN in _asked(client, game_id, "caller", unknown)
    assert _sees(game_id, "rival", name) == ((True, True) if looker else (False, False))
    assert (UNSEEN in _asked(client, game_id, "rival", card_id)) is (looker is None)

    game = store.get(game_id)
    game.find_by_id(game.exile[0].id).face_up = True  # turned face up: public
    store.replace(game_id, game)
    assert _sees(game_id, "caller", name) == (True, True)


def test_a_public_copy_says_nothing_about_a_second_one_foretold() -> None:
    name = "Saw It Coming"
    entry: dict[str, Any] = row(
        1,
        "foretell",
        player="rival",
        card=name,
        snapshot={"graveyards": {"rival": [name]}, "exile": [name], "face_down": []},
    )["payload"]

    for redact in (visibility.redact_log_entry, visibility.redact_blind_log_entry):
        assert redact(entry, "caller")["detail"]["card"] == "<hidden>"
        assert redact(entry, "rival")["detail"]["card"] == name


def test_a_morph_under_its_cast_trigger_is_masked_despite_a_public_copy() -> None:
    name = "Brine Elemental"
    entry: dict[str, Any] = row(
        1,
        "cast",
        player="rival",
        card=name,
        snapshot={
            "graveyards": {"rival": [name]},
            "stack": [
                {"name": "", "kind": "spell"},
                {"name": "Beast Whisperer", "kind": "ability"},
            ],
            "face_down": [{"zone": "stack", "index": 0, "lookers": ["rival"], "name": name}],
        },
    )["payload"]

    for redact in (visibility.redact_log_entry, visibility.redact_blind_log_entry):
        assert redact(entry, "caller")["detail"]["card"] == "<hidden>"
        assert redact(entry, "rival")["detail"]["card"] == name


def test_the_id_check_stands_while_the_other_seat_is_deciding(
    client: TestClient, game_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    card_id, _ = _exile_face_down(game_id, "rival")
    pending = SimpleNamespace(decision=SimpleNamespace(player="rival", cards=()))
    monkeypatch.setattr(store, "paused_command", lambda _game: (None, (), pending))
    uid = next(u for u, p in store.seat_uids(game_id).items() if p == "caller")

    answer = client.post(
        f"/api/games/{game_id}/advice",
        params={"uid": uid},
        json={"player": "caller", "body": {"card_id": card_id}},
    )

    assert UNSEEN in answer.text
