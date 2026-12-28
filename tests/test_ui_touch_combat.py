"""Combat on a touch screen: All chooses every attacker, a number shows which
creature blocks which, and a line says what to tap next.
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
import touch_page as harness
from test_ui_viewport_layout import _card, _crowded_state
from touch_page import GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture
from ui_node import requires_node, run_module

GAME = f"/api/games/{GAME_ID}"
ALL = "#rail-pass button[data-testid='attack-all']"
CONFIRM = "#rail-pass button[data-testid='decision-confirm']"
PASS = "#rail-pass button[data-testid='pass']"
LINE = "document.querySelector('#combat-line')"


def _card_at(card_id: str) -> str:
    return f'#mtg-board .card[data-card-id="{card_id}"]'


def _number(card_id: str) -> str:
    return f"document.querySelector('{_card_at(card_id)} .block-number')?.textContent"


def _marked_js(mark: str) -> str:
    return (
        f"[...document.querySelectorAll('#mtg-board .card.{mark}')]"
        ".map((c) => c.dataset.cardId).sort()"
    )


def _marked(page: TouchPage, mark: str) -> list[str]:
    return page.js(_marked_js(mark))


def _wait_marked(page: TouchPage, mark: str, expected: list[str]) -> None:
    # a tap is drawn only after the click, so the marks follow it a moment later
    page.wait(f"JSON.stringify({_marked_js(mark)}) === JSON.stringify({json.dumps(expected)})")


def _open(page: TouchPage, monkeypatch: pytest.MonkeyPatch, kind: str | None, **over: Any) -> None:
    state = {**_crowded_state(), **over}
    # a mana cost, so that equal creatures are not drawn as one pile of tokens
    state["battlefield"] = [
        _card(f"{seat}-c{i}", seat, "Creature - Bear", "battlefield", mana_cost="{G}")
        for seat in ("alice", "bob")
        for i in range(3)
    ]
    state["priority_holder"] = state["you"]
    if kind:
        state["pending_decision"] = {
            "kind": kind,
            "player": "alice",
            "prompt": "Declare",
            "generation": 1,
        }
    monkeypatch.setitem(harness._READS, GAME, state)
    page.posts.clear()
    page.screen(844, 390)
    page.open(f"{GAME_PATH}?touch-ui=1")


def _posted(page: TouchPage, action: str) -> list[Any]:
    """The bodies posted to `action`, after giving a stray one time to arrive."""
    deadline = time.monotonic() + 10
    while True:
        bodies = [body for path, body in page.posts if path.split("?")[0] == f"{GAME}/{action}"]
        if bodies or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    time.sleep(0.5)
    return [body for path, body in page.posts if path.split("?")[0] == f"{GAME}/{action}"]


def test_all_attacks_and_a_tap_takes_one_out(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the step is still the one before the question while it is pending
    _open(touch_page, monkeypatch, "declare_attackers", step="beginning_of_combat")
    touch_page.wait(f'!!document.querySelector("{ALL}")')
    touch_page.tap(ALL)
    _wait_marked(touch_page, "attacking", ["alice-c0", "alice-c1", "alice-c2"])
    touch_page.tap(_card_at("alice-c1"))
    _wait_marked(touch_page, "attacking", ["alice-c0", "alice-c2"])
    touch_page.tap(CONFIRM)
    (body,) = _posted(touch_page, "actions/attack")
    assert sorted((a["card_id"], a["defender"]) for a in body["attackers"]) == [
        ("alice-c0", "bob"),
        ("alice-c2", "bob"),
    ]


def test_blockers_and_their_attackers_share_numbers(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _open(
        touch_page,
        monkeypatch,
        "declare_blockers",
        step="declare_attackers",
        active_player="bob",
    )
    touch_page.wait(f"{LINE}?.textContent.startsWith('Tap your creature')")
    for blocker, attacker in [("alice-c0", "bob-c0"), ("alice-c1", "bob-c1")]:
        touch_page.tap(_card_at(blocker))
        touch_page.wait(f"{LINE}.textContent.startsWith('Now tap the attacker')")
        touch_page.tap(_card_at(attacker))
    touch_page.wait(f"{_number('bob-c1')} === '2'")
    for card_id, number in [("alice-c0", "1"), ("bob-c0", "1"), ("alice-c1", "2"), ("bob-c1", "2")]:
        assert touch_page.js(_number(card_id)) == number, card_id
    assert _marked(touch_page, "blocking") == ["alice-c0", "alice-c1"]
    assert _marked(touch_page, "attacking") == []
    touch_page.tap(CONFIRM)
    (body,) = _posted(touch_page, "actions/declare-blockers")
    assert sorted((b["blocker"], b["blocked"]) for b in body["blocks"]) == [
        ("alice-c0", "bob-c0"),
        ("alice-c1", "bob-c1"),
    ]


def test_pass_sends_one_pass(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _open(touch_page, monkeypatch, None)
    touch_page.wait(f'!!document.querySelector("{PASS}")')
    assert touch_page.js(f"{LINE}.hidden")
    touch_page.tap(PASS)
    assert len(_posted(touch_page, "actions/pass-priority")) == 1


@requires_node
def test_attack_all_and_block_numbers() -> None:
    state = {
        "you": "alice",
        "players": [{"username": "alice"}, {"username": "bob"}],
        "battlefield": [
            _card("a", "alice", "Creature", "battlefield"),
            _card("b", "alice", "Creature", "battlefield"),
            _card("t", "alice", "Creature", "battlefield", tapped=True),
            _card("d", "alice", "Creature", "battlefield", keywords=["Defender"]),
            _card("w", "bob", "Planeswalker", "battlefield"),
        ],
    }
    every, numbers = run_module(
        "combat.js",
        "[m.attackAll(state), m.blockNumbers({x: 'p', y: 'q', z: 'p'})]",
        state=state,
    )
    assert every == {"a": "bob", "b": "bob"}
    assert numbers == {"x": 1, "p": 1, "y": 2, "q": 2, "z": 1}
