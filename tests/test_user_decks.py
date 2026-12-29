"""Own decks per login (`/api/me/decks`), the deck facts, and the deck a game keeps."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from oidc_testkit import ISSUER, bearer_header, generate_keypair, jwks, token

from magic_cards_model_api import schemas, user_decks
from magic_cards_model_api.store import store

LEGAL = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"


@pytest.fixture(scope="module")
def private_key():
    return generate_keypair()


@pytest.fixture()
def login(monkeypatch: pytest.MonkeyPatch, private_key):
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_JWKS_STATIC", json.dumps(jwks(private_key)))
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)
    subs: list[str] = []

    def headers(sub: str) -> dict[str, str]:
        subs.append(f"decks-{sub}")
        return bearer_header(token(private_key, sub=f"decks-{sub}"))

    yield headers
    for sub in set(subs):
        for deck in store.list_user_decks(sub):
            store.delete_user_deck(sub, deck.id)


def _create(client: TestClient, headers: dict[str, str], name="Aggro bears", text=LEGAL) -> dict:
    response = client.post("/api/me/decks", json={"name": name, "text": text}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_create_change_copy_delete(client: TestClient, login) -> None:
    me = login("a")
    deck = _create(client, me)
    assert (deck["valid"], deck["type"], deck["colors"], deck["cover_card"]) == (
        True,
        "Aggro",
        ["R", "G"],
        "Lightning Bolt",
    )
    url = f"/api/me/decks/{deck['id']}"
    change = {"name": "Bears", "text": "4 Mountain\n4 Nosuchcard", "updated_at": deck["updated_at"]}
    changed = client.put(url, json=change, headers=me).json()
    assert changed["name"] == "Bears" and changed["valid"] is False
    assert [e["card"] for e in changed["errors"]] == ["Nosuchcard"]
    # A second save from the same read is refused.
    assert client.put(url, json=change, headers=me).status_code == 409
    copied = client.post(f"{url}/copy", json={}, headers=me).json()
    assert (copied["name"], copied["text"]) == ("Bears copy", change["text"])
    listed = client.get("/api/me/decks", headers=me).json()["decks"]
    assert [d["id"] for d in listed] == [deck["id"], copied["id"]]
    assert "text" not in listed[0] and listed[0]["errors"]
    assert client.delete(url, headers=me).status_code == 204
    assert client.get(url, headers=me).status_code == 404


def test_another_login_and_no_login_find_nothing(client: TestClient, login) -> None:
    deck = _create(client, login("a"))
    url = f"/api/me/decks/{deck['id']}"
    body = {"name": "x", "text": LEGAL, "updated_at": deck["updated_at"]}
    for headers in (login("b"), {}):
        assert client.get(url, headers=headers).status_code == 404
        assert client.put(url, json=body, headers=headers).status_code == 404
        assert client.post(f"{url}/copy", json={}, headers=headers).status_code == 404
        assert client.delete(url, headers=headers).status_code == 404
        start = {
            "players": [
                {"username": "me", "deck_id": deck["id"]},
                {"username": "them", "decklist_text": LEGAL},
            ]
        }
        assert client.post("/api/lobby/games", json=start, headers=headers).status_code == 404
    assert client.get("/api/me/decks", headers=login("b")).json() == {"decks": []}


def test_the_limits(client: TestClient, login, monkeypatch: pytest.MonkeyPatch) -> None:
    me = login("a")
    monkeypatch.setattr(user_decks, "MAX_DECKS_PER_LOGIN", 1)
    long = "#" * (schemas.MAX_DECK_TEXT_BYTES + 1)
    response = client.post("/api/me/decks", json={"name": "x", "text": long}, headers=me)
    assert response.status_code == 422
    deck = _create(client, me)
    response = client.post(f"/api/me/decks/{deck['id']}/copy", json={}, headers=me)
    assert response.status_code == 409


def test_a_deck_over_the_card_cap_is_saved_but_starts_no_game(client: TestClient, login) -> None:
    me = login("a")
    huge = "999999999 Mountain"
    deck = _create(client, me, text=huge)
    assert deck["valid"] is False and "500" in deck["errors"][0]["message"]
    checked = client.post("/api/decks/validate", json={"text": huge}).json()
    assert checked["errors"] == deck["errors"]
    start = {
        "players": [
            {"username": "me", "deck_id": deck["id"]},
            {"username": "them", "decklist_text": LEGAL},
        ]
    }
    assert client.post("/api/lobby/games", json=start, headers=me).status_code == 400


def test_a_game_keeps_its_own_copy_and_the_deck_stays_private(client: TestClient, login) -> None:
    me = login("a")
    deck = _create(client, me, name="Secret plan")
    bundled = client.get("/api/decks/boros_energy.txt").json()["text"]
    assert user_decks.seat_deck(bundled).deck_name == "Boros energy"
    started = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "me", "deck_id": deck["id"]},
                {"username": "them", "decklist_text": LEGAL, "ai": True},
            ]
        },
        headers=me,
    )
    assert started.status_code == 200, started.text
    game_id, uids = started.json()["game_id"], started.json()["seat_uids"]
    try:
        assert client.delete(f"/api/me/decks/{deck['id']}", headers=me).status_code == 204
        assert store.decklists(game_id)["me"] == LEGAL
        kept = store.seat_decks(game_id)
        assert (kept["me"].deck_id, kept["me"].deck_name) == (deck["id"], "Secret plan")
        assert kept["them"].deck_id is None
        assert kept["them"].deck_fingerprint == kept["me"].deck_fingerprint
        # What the opponent and the AI seat can read says nothing of the deck.
        for path in (f"/api/games/{game_id}", f"/api/lobby/games/{game_id}/seats"):
            seen = client.get(path, params={"uid": uids["them"]}).text
            assert "Secret plan" not in seen and deck["id"] not in seen
        seats = client.get(f"/api/lobby/games/{game_id}/seats", params={"uid": uids["them"]})
        assert next(s for s in seats.json()["seats"] if s["player"] == "me")["decklist"] is None
    finally:
        store.delete(game_id)


def test_the_bundled_deck_facts(client: TestClient) -> None:
    decks = client.get("/api/deck-facts").json()["decks"]
    facts = {d["file"]: d for d in decks}
    assert len(facts) == len(client.get("/api/decks").json()["decks"])
    energy = facts["boros_energy.txt"]
    assert (energy["name"], energy["type"], energy["colors"]) == ("Boros energy", None, ["W", "R"])
    assert facts["dimir_control.txt"]["type"] == "Control"
