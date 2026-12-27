"""A seat's two hot reads stay cheap without changing what they answer.

`fetch_state` revalidates with the state route's ETag, and `recent_log` asks
the log route for its tail instead of the whole ledger.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from conftest import add_card
from fastapi.testclient import TestClient

from magic_cards_model_api.main import app
from magic_cards_model_api.seatkit import Seats, log_headline
from magic_cards_model_api.store import store


@pytest.fixture()
def statuses(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Every state read's status, over a `TestClient` standing in for httpx."""
    seen: list[int] = []

    def wired(*args: Any, **kwargs: Any) -> TestClient:
        http = TestClient(app)
        real_get = http.get

        def get(url: str, **kw: Any) -> Any:
            response = real_get(url, **kw)
            if url.count("/") == 3 and url.startswith("/api/games/"):
                seen.append(response.status_code)
            return response

        http.get = get  # type: ignore[method-assign]
        return http

    monkeypatch.setattr(httpx, "Client", wired)
    return seen


def uid_of(game_id: str, player: str) -> str:
    return next(uid for uid, name in store.seat_uids(game_id).items() if name == player)


def test_an_unchanged_board_is_revalidated_and_handed_back_fresh(
    client: TestClient, game: str, statuses: list[int]
) -> None:
    add_card(client, game, "Mountain", "alice", "hand")
    seats = Seats("http://testserver", game)
    uid = uid_of(game, "alice")

    first = seats.seat_for(uid).fetch_state()
    expected = repr(first)
    first["hands"].clear()  # callers mutate what they are handed
    # a `Seat` is minted per tool call, so the body has to outlive it
    seat = seats.seat_for(uid)
    again = seat.fetch_state()

    assert statuses == [200, 304]
    assert repr(again) == expected
    assert seat.last_state_status == 200

    with_contents = seat.fetch_state(include_contents=True)
    assert "library_contents" in with_contents
    assert "library_contents" not in seat.fetch_state()
    assert statuses == [200, 304, 200, 304]

    add_card(client, game, "Island", "alice", "hand")
    changed = seat.fetch_state()
    assert statuses[-1] == 200
    assert len(changed["hands"]["alice"]) == 2


def full_tail(client: TestClient, game_id: str, uid: str, since: int, limit: int) -> dict:
    """`recent_log` as computed from the whole, unlimited log."""
    payload = client.get(f"/api/games/{game_id}/log", params={"uid": uid, "since": since}).json()
    entries, last_seq = payload["log"], payload["last_seq"]
    while entries and entries[-1]["action"] == "(unrecorded)":
        last_seq = entries.pop()["seq"] - 1
    entries = [entry for entry in entries if entry["action"] != "(unrecorded)"]
    kept = entries[-limit:]
    return {
        "entries": [log_headline(entry) for entry in kept],
        "last_seq": last_seq,
        "omitted": len(entries) - len(kept),
    }


@pytest.mark.parametrize("trailing", [0, 2])
@pytest.mark.parametrize("player", ["alice", "bob"])
def test_the_log_tail_answers_what_the_whole_log_did(
    client: TestClient, game: str, statuses: list[int], player: str, trailing: int
) -> None:
    for n in range(12):
        row = {"action": "pass_priority", "detail": {"player": "alice", "n": n}, "reasoning": "r"}
        store.append_record(game, row)
        store.append_record(game, {"action": "script_run", "detail": {"player": "alice"}})
        if n % 5 == 0:
            store.append_record(game, {})  # still being written
    for _ in range(trailing):
        store.append_record(game, {})
    store.append_record(game, {"action": "script_run", "detail": {"player": "alice"}})
    uid = uid_of(game, player)
    seat = Seats("http://testserver", game).seat_for(uid)

    for since, limit in [(0, 1), (0, 15), (0, 100), (20, 3), (999, 5)]:
        assert seat.recent_log(since=since, limit=limit) == full_tail(
            client, game, uid, since, limit
        ), (since, limit)


def test_the_log_tail_loads_only_its_tail(
    client: TestClient, game: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(200):
        store.append_record(game, {"action": "pass_priority", "detail": {"player": "alice"}})
    loaded: list[int] = []
    real = store.records_since

    def counting(game_id: str, since: int) -> list[dict[str, Any]]:
        rows = real(game_id, since)
        loaded.append(len(rows))
        return rows

    monkeypatch.setattr(store, "records_since", counting)
    answer = client.get(f"/api/games/{game}/log", params={"limit": 15}).json()

    assert loaded == [15]
    assert len(answer["log"]) == 15
    assert answer["omitted"] == answer["last_seq"] - 15
