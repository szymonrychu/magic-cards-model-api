"""`GET .../review?boards=false`, the replay page's own read."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_review import _played_out, _review

from magic_cards_model_api.store import store


def test_without_boards_no_state_is_decoded_and_the_full_review_stays_whole(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = _played_out(client)
    game_id, key = info["game_id"], info["admin_key"]
    try:
        with monkeypatch.context() as patch:
            for name in ("record_state", "record_states_for_seqs"):
                patch.setattr(type(store), name, lambda *args: pytest.fail("decoded a state"))
            quick = _review(client, game_id, key=key, boards="false").json()
        full = _review(client, game_id, key=key).json()

        derived = ("decisions", "dsl_coverage", "entries")
        assert any(row["legal_actions_before"] for row in full["entries"])
        assert quick["entries"] == [
            {k: v for k, v in row.items() if k != "legal_actions_before"} for row in full["entries"]
        ]
        assert quick["exact_frames"]
        assert quick["decisions"] == {} and quick["dsl_coverage"] == {}
        assert any(row["board"] for rows in full["decisions"].values() for row in rows)
        assert {k: v for k, v in quick.items() if k not in derived} == {
            k: v for k, v in full.items() if k not in derived
        }
        assert _review(client, game_id, key=key, boards="false").json() == quick
        assert _review(client, game_id, key=key).json() == full
    finally:
        client.delete(f"/api/games/{game_id}", params={"key": key})
