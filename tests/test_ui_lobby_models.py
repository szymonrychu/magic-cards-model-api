"""The route that fills the lobby's model/effort choice."""

from __future__ import annotations


def test_the_route_lists_the_seat_pools_pairs_default_first(client, monkeypatch) -> None:
    monkeypatch.setenv("SEAT_POOLS", "opus/low=a,sonnet/high=b")
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    assert client.get("/api/lobby/seat-pairs").json() == {
        "pairs": [{"model": "opus", "effort": "low"}, {"model": "sonnet", "effort": "high"}],
        "sessions": True,
    }
