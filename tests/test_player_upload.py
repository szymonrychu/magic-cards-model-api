"""Game documents and deck notes reach any-rag once, are retried, and go after 90 days."""

from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import player_document, player_upload, session_seats, visibility
from magic_cards_model_api.store import store

SECRET = "fake-client-secret-for-test"
TOKEN = "fake-access-token-for-test"
ENV = {
    "PLAYER_RAG_URL": "http://rag",
    "PLAYER_RAG_TENANT": "players",
    "PLAYER_RAG_TOKEN_URL": "http://login/token",
    "PLAYER_RAG_CLIENT_ID": "writer",
    "PLAYER_RAG_CLIENT_SECRET": SECRET,
    "PLAYER_RAG_SINCE": "2020-01-01T00:00:00Z",
}
SINCE = datetime(2020, 1, 1, tzinfo=UTC)


class Rag:
    """A fake login and a fake any-rag that answers `status`."""

    def __init__(self) -> None:
        self.status = 202
        self.calls: list[tuple[str, str, str]] = []
        self.logins = 0
        self.pending: set[str] = set()
        settings = player_upload.Settings.from_env(ENV)
        assert settings is not None
        self.uploader = player_upload.Uploader(
            settings, self.pending.__contains__, httpx.MockTransport(self._answer)
        )

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "login":
            assert request.read() == b"grant_type=client_credentials"
            self.logins += 1
            return httpx.Response(200, json={"access_token": TOKEN})
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.headers["x-any-rag-tenant"] == "players"
        self.calls.append((request.method, request.url.path, request.read().decode()))
        return httpx.Response(self.status, text=json.dumps({"error": TOKEN}))


@pytest.fixture
def rag() -> Iterator[Rag]:
    def clear() -> None:
        for row in store.player_documents():
            store.delete_player_document(row["path"])

    clear()
    yield Rag()
    clear()


def _game(client: TestClient, over: bool = True) -> str:
    players = [{"username": name, "is_agent": True} for name in ("Zelda", "Morgan")]
    info = client.post("/api/games", json={"players": players, "active_player": "Zelda"}).json()
    if over:
        body = {"player": "Morgan", "reasoning": "lost"}
        url = f"/api/games/{info['game_id']}/actions/concede"
        assert client.post(url, json=body).status_code == 200
    return info["game_id"]


def test_a_finished_game_is_uploaded_once_and_retried(
    client: TestClient, rag: Rag, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    game_id = _game(client)
    player_upload.expect(game_id, "Zelda", SINCE)
    rag.pending.add(game_id)
    rag.uploader.sweep()
    assert rag.calls == [] and rag.logins == 0  # its reviews are still being written

    rag.pending.clear()
    rag.status = 503
    rag.uploader.sweep()
    rag.status = 202
    rag.uploader.sweep()
    rag.uploader.sweep()

    assert [call[:2] for call in rag.calls] == [("POST", "/api/v1/collections/docs/documents")] * 2
    body = rag.calls[-1][2]
    # any-rag gives a label to the file before it.
    order = [
        f'filename="games/{game_id}/seat-2.md"',
        f"# Game {game_id}",
        "kind=game",
        "game_kind=",
    ]
    assert [body.index(part) for part in order] == sorted(body.index(part) for part in order)
    assert "game_kind=game against an AI player" in body
    assert "503" in caplog.text
    assert SECRET not in caplog.text and TOKEN not in caplog.text


def test_only_games_that_ended_after_the_start_time_are_due(client: TestClient, rag: Rag) -> None:
    player_upload.expect(_game(client), "Zelda", datetime.now(UTC) + timedelta(minutes=1))
    assert store.player_documents() == []

    player_upload.expect(_game(client, over=False), "Zelda", SINCE)
    rag.uploader.sweep()
    assert rag.calls == [] and len(store.player_documents()) == 1  # waits for the end


def test_an_uploaded_document_is_not_due_again(client: TestClient, rag: Rag) -> None:
    game_id = _game(client)
    for _ in range(2):
        player_upload.expect(game_id, "Zelda", SINCE)
        rag.uploader.sweep()
    assert len(rag.calls) == 1


def test_a_game_broken_off_is_not_uploaded(client: TestClient, rag: Rag) -> None:
    before, after = _game(client, over=False), _game(client, over=False)
    store.delete(before)
    player_upload.expect(before, "Zelda", SINCE)
    assert store.player_documents() == []

    player_upload.expect(after, "Zelda", SINCE)
    store.delete(after)
    rag.uploader.sweep()
    assert [call[0] for call in rag.calls] == ["DELETE"]
    assert store.player_documents() == []


def test_a_scored_match_is_known_by_its_row(
    client: TestClient, rag: Rag, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = store.archived
    monkeypatch.setattr(
        store,
        "archived",
        lambda game_id: dataclasses.replace(real(game_id), owner_user_id=visibility.SIM_OWNER),
    )
    game_id = _game(client)
    row = {"game_id": game_id, "counts_for_scores": True}
    monkeypatch.setattr(store, "list_sim_claude_matches", lambda limit: [row])
    player_upload.expect(game_id, "Zelda", SINCE)
    rag.uploader.sweep()
    assert "simulator match that counts" in rag.calls[0][2]


def test_broken_deck_notes_do_not_hold_the_game_back(
    client: TestClient,
    rag: Rag,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(_: str) -> None:
        raise ValueError("text of the notes")

    monkeypatch.setattr(player_upload, "deck_notes", broken)
    monkeypatch.setattr(store, "decklists", lambda _: {"Zelda": "60 Forest\n"})
    player_upload.expect(_game(client), "Zelda", SINCE)
    rag.uploader.sweep()
    assert [call[0] for call in rag.calls] == ["POST"]
    assert "ValueError" in caplog.text and "text of the notes" not in caplog.text


def test_a_scored_match_is_uploaded_after_its_cleanup(
    client: TestClient, rag: Rag, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = store.archived
    monkeypatch.setattr(
        store,
        "archived",
        lambda game_id: dataclasses.replace(real(game_id), owner_user_id=visibility.SIM_OWNER),
    )
    marked, unmarked, cancelled = _game(client), _game(client), _game(client, over=False)
    monkeypatch.setattr(visibility, "SCORED_GAMES", {marked, cancelled})
    for game_id in (marked, unmarked, cancelled):
        player_upload.expect(game_id, "Zelda", SINCE)
        store.delete(game_id)
    visibility.SCORED_GAMES.clear()

    rag.uploader.sweep()

    assert [call[0] for call in rag.calls] == ["POST", "DELETE"]  # the cancelled one
    assert marked in rag.calls[0][2] and "simulator match that counts" in rag.calls[0][2]


def test_a_refused_document_is_dropped(
    client: TestClient, rag: Rag, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object) -> str:
        raise player_document.Refused

    player_upload.expect(_game(client), "Zelda", SINCE)
    monkeypatch.setattr(player_document, "build", refuse)
    rag.uploader.sweep()
    assert [call[0] for call in rag.calls] == ["DELETE"] and store.player_documents() == []


def test_documents_go_after_90_days(
    client: TestClient, rag: Rag, monkeypatch: pytest.MonkeyPatch
) -> None:
    game_id = _game(client)
    player_upload.expect(game_id, "Zelda", SINCE)
    rag.uploader.sweep()
    rows = [
        {**row, "stored_at": datetime.now(UTC) - timedelta(days=91)}
        for row in store.player_documents()
    ]
    with monkeypatch.context() as patched:
        patched.setattr(store, "player_documents", lambda: rows)
        rag.status = 500
        rag.uploader.sweep()
        rag.status = 404
        rag.uploader.sweep()
    path = f"/api/v1/collections/docs/documents/games/{game_id}/seat-2.md"
    assert [call[:2] for call in rag.calls[1:]] == [("DELETE", path)] * 2
    assert store.player_documents() == []


def test_deck_notes_leave_out_game_reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    notes = (
        "# storm\n\nIntro.\n\n## Seat report: game 83711791 vs tron\nOLD\n### Applied\nOLD\n"
        "## Sequencing\nRituals first.\n### Seen from across the table\nOLD\n### Mana\nCount red.\n"
        "## Game of the mirror\nOLD\n## Notes on game 0a1b2c3d\nOLD\n"
        "## Game plan\nA.\n## Game changers\nB.\n## Changes 20260912\nC.\n"
    )
    kept = player_upload.without_game_reports(notes)
    assert kept == (
        "# storm\n\nIntro.\n\n## Sequencing\nRituals first.\n### Mana\nCount red.\n"
        "## Game plan\nA.\n## Game changers\nB.\n## Changes 20260912\nC.\n"
    )

    deck = tmp_path / "decks" / "storm"
    deck.mkdir(parents=True)
    signature = {"signature": [{"cards": ["Grapeshot"], "min": 2, "why": "the kill"}]}
    (deck / "archetype.json").write_text(json.dumps({"archetype": "storm", **signature}))
    (deck / "decklist.txt").write_text("4 Grapeshot\n56 Mountain\n")
    (deck / "NOTES.md").write_text(notes)
    monkeypatch.setenv("GUIDES_ROOT", str(tmp_path))
    monkeypatch.delenv("GUIDES_PATH", raising=False)
    assert player_upload.deck_notes("4 Grapeshot\n56 Mountain\n") == ("notes/storm.md", kept)
    assert player_upload.deck_notes("60 Forest\n") is None


def test_two_sessions_of_one_seat_give_one_upload_with_both_thoughts(
    client: TestClient, rag: Rag
) -> None:
    game_id = _game(client)
    noting = {"Zelda"}
    listed = [
        {"name": n, "uid": n, "key": f"seat/{game_id}/Zelda", "phase": phase}
        for n, phase in (("first", "Finished"), ("second", "Running"))
    ]

    class Operator:
        def sessions(self, pool: str) -> list[dict]:
            return listed

        def token(self, pool: str) -> str:
            return "fake-pool-token-for-test"

        def events(self, pool: str, name: str) -> list[dict]:
            if name == "second":
                rag.uploader.sweep()  # while its seat is being released
            event = {"type": "agent.thinking", "turn_id": name, "text": f"the {name} thought"}
            return [{**event, "time": datetime.now(UTC).isoformat()}]

        def stop(self, pool: str, name: str) -> None:
            pass

    seats = session_seats.SessionSeats(
        Operator(),  # type: ignore[arg-type]
        {("model", "low"): "pool"},
        brief=lambda *_: "",
        probe=session_seats.probe_game,
        uid_of=lambda game, player: "fake-uid",
        buddy_pool="buddies",
        note_pending=lambda game, player: player in noting,
        game_left=lambda game, player: player_upload.expect(game, player, SINCE),
    )
    rag.uploader._reviews_pending = lambda g: seats.after_pending(g) or seats.holds(g)

    seats._tick_pool("pool")
    rag.uploader.sweep()
    assert store.player_documents() and rag.calls == []  # the second still files its note

    noting.clear()
    seats._tick_pool("pool")
    rag.uploader.sweep()
    rag.uploader.sweep()

    ((method, _, body),) = rag.calls
    assert method == "POST" and "the first thought" in body and "the second thought" in body


def test_uploads_are_off_unless_everything_is_set(caplog: pytest.LogCaptureFixture) -> None:
    assert player_upload.Settings.from_env({}) is None and not caplog.text
    for name, value in (("CLIENT_SECRET", ""), ("SINCE", ""), ("SINCE", "2027-01-01T00:00:00")):
        assert player_upload.Settings.from_env({**ENV, f"PLAYER_RAG_{name}": value}) is None
    assert caplog.text.count("game documents are not uploaded") == 3
    assert SECRET not in caplog.text
    assert SECRET not in repr(player_upload.Settings.from_env(ENV))
