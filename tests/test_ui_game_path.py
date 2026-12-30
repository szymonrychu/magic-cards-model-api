"""The URL the page polls a game on, checked against the real router."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_the_router_answers_that_path_and_404s_the_slashed_one(
    client: TestClient, game: str
) -> None:
    """No trailing slash: the router carries sibling routes under the same
    prefix, so redirect-slashes never fires and the slashed form is a 404."""
    assert client.get(f"/api/games/{game}").status_code == 200
    assert client.get(f"/api/games/{game}/", follow_redirects=True).status_code == 404
