"""Equal lands on a touch screen are one pile, and a tap on it opens it."""

from __future__ import annotations

import pytest
from test_ui_viewport_layout import _crowded_state
from touch_page import _READS, GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401

_PILE = "#my-lands .card:has(.pile-count)"
_LANDS = "document.querySelectorAll('#my-lands .card').length"


def test_a_tap_opens_a_pile_and_a_land_in_it_is_tapped_as_usual(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = {**_crowded_state(), "turns_taken": 5}
    for card in state["battlefield"]:
        if card["id"].startswith("alice-l"):
            card["name"] = "Forest"
    monkeypatch.setitem(_READS, f"/api/games/{GAME_ID}", state)
    touch_page.screen(844, 390)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    touch_page.wait("[...document.styleSheets].some((s) => s.href?.endsWith('touch/board.css'))")
    # three tapped Forests and four untapped ones
    counts = touch_page.js(
        "[...document.querySelectorAll('#my-lands .pile-count')].map((c) => c.textContent)"
    )
    assert counts == ["x3", "x4"]
    assert touch_page.js(_LANDS) == 2

    touch_page.tap(f"{_PILE}:not(.tapped)")
    touch_page.wait(f"{_LANDS} === 5")
    assert touch_page.js("document.querySelector('#popover').hidden")

    touch_page.tap("#my-lands .card[data-card-id='alice-l4']")
    touch_page.wait("!document.querySelector('#popover').hidden")
    assert touch_page.js("document.querySelector('#popover .menu-title').textContent") == "Forest"

    # the next turn, in the same round of the table: the pile is closed again
    monkeypatch.setitem(_READS, f"/api/games/{GAME_ID}", {**state, "turns_taken": 6})
    touch_page.wait(f"{_LANDS} === 2")
