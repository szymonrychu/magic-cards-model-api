"""A poll of an unchanged board is a 304 that builds no view, and one viewer's
tag never answers another's read (`revision.py`)."""

from __future__ import annotations

import sys

from conftest import add_card

from magic_cards_model_api import seatkit
from magic_cards_model_api.store import store


def _read(client, game_id: str, uid: str, etag: str | None = None):
    headers = {"If-None-Match": etag} if etag else {}
    return client.get(f"/api/games/{game_id}", params={"uid": uid}, headers=headers)


def test_an_unchanged_poll_builds_no_board_and_a_change_is_seen(client, game, monkeypatch):
    uids = {name: uid for uid, name in store.seat_uids(game).items()}
    first = _read(client, game, uids["alice"])

    with monkeypatch.context() as patched:
        patched.setattr(
            sys.modules["magic_cards_model_api.app"], "state_view", lambda *a, **k: 1 / 0
        )
        again = _read(client, game, uids["alice"], first.headers["etag"])
    assert again.status_code == 304
    assert again.content == b""

    add_card(client, game, "Lightning Bolt", "alice", "hand")
    changed = _read(client, game, uids["alice"], first.headers["etag"])
    assert changed.status_code == 200
    assert [c["name"] for c in changed.json()["hands"]["alice"]] == ["Lightning Bolt"]


def test_one_viewers_tag_never_answers_another_viewer(client, game):
    add_card(client, game, "Lightning Bolt", "alice", "hand")
    add_card(client, game, "Grizzly Bears", "bob", "hand")
    uids = {name: uid for uid, name in store.seat_uids(game).items()}
    alices = _read(client, game, uids["alice"]).headers["etag"]

    for uid, own in ((uids["bob"], ["Grizzly Bears"]), ("", [])):
        answer = _read(client, game, uid, alices)
        assert answer.status_code == 200
        assert [c["name"] for c in answer.json()["hands"]["bob"]] == own
        assert answer.json()["hands"]["alice"] == []


def test_the_seat_state_cache_is_bounded_and_forgets_a_gone_game(client, game, monkeypatch):
    monkeypatch.setattr(seatkit, "STATE_CACHE_MAX", 1)
    cache: dict = {}
    seats = []
    for uid, name in store.seat_uids(game).items():
        seat = seatkit.Seat(name, uid, "http://testserver", game, state_cache=cache)
        seat.http = client
        seat.fetch_state()
        seats.append(seat)
    assert list(cache) == [(game, seats[-1].uid, False)]

    store.delete(game)
    seats[-1].fetch_state()
    assert cache == {}
