"""Pytest plugin: keep one real board per `DecisionKind`, as the deciding seat
sees it, in web/src/questions/payloads/. Run it over the tests that stage them:

    uv run pytest -p no:randomly -p scripts.capture_question_payloads tests/test_decision_kinds.py ...
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api.store import store
from scripts.generate_payload_fixtures import render

OUT = Path(__file__).resolve().parent.parent / "web" / "src" / "questions" / "payloads"
_GAME = re.compile(r"/api/games/([0-9a-f]{32})")
_taken: set[str] = set()


def _keep(client: TestClient, original, url: str, body: dict) -> None:
    pending = body.get("pending_decision")
    match = _GAME.search(url)
    if not pending or not match or pending.get("kind") in _taken:
        return
    seats = {name: uid for uid, name in store.seat_uids(match[1]).items()}
    uid = seats.get(pending["player"])
    if uid is None:
        return
    view = original(client, "GET", f"/api/games/{match[1]}", params={"uid": uid})
    if view.status_code != 200 or not view.json().get("pending_decision"):
        return
    board = view.json()
    kind = board["pending_decision"]["kind"]
    if kind in _taken:
        return
    _taken.add(kind)
    (OUT / f"{kind}.json").write_text(render(board))


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    original = TestClient.request

    def request(self, method, url, *args, **kwargs):
        response = original(self, method, url, *args, **kwargs)
        if response.headers.get("content-type", "").startswith("application/json"):
            body = response.json()
            if isinstance(body, dict):
                _keep(self, original, str(url), body)
        return response

    TestClient.request = request
