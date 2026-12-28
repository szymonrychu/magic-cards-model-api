"""Tap a card, hold a card on a touch screen: the card view with its actions,
the held card that stays, and a target chosen by the first tap.
"""

from __future__ import annotations

import json
import time

import pytest
import touch_page as harness
from test_ui_viewport_layout import _card, _crowded_state
from touch_page import GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture

LAND = "#my-hand .card[data-card-id='land']"
VIEW = "document.querySelector('#popover.card-view:not([hidden])')"
ZOOM = "!document.querySelector('#card-zoom').hidden"
PLAY = "#popover.card-view button.option"


@pytest.fixture
def page(touch_page: TouchPage, monkeypatch: pytest.MonkeyPatch) -> TouchPage:  # noqa: F811
    state = _crowded_state()
    state["hands"]["alice"][0] = _card("land", "alice", "Basic Land - Forest", "hand")
    monkeypatch.setitem(harness._READS, f"/api/games/{GAME_ID}", state)
    touch_page.posts.clear()
    return touch_page


def _finger(page: TouchPage, x: float, y: float, held: float = 0.0) -> None:
    page.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
    time.sleep(held)
    page.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])


def _middle(page: TouchPage, selector: str) -> list[float]:
    return page.js(
        f"(() => {{ const r = document.querySelector({json.dumps(selector)})"
        ".getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
    )


def _posts(page: TouchPage, at_least: int = 0) -> list[str]:
    """The paths posted so far, after giving a stray one time to arrive."""
    deadline = time.monotonic() + 10
    while len(page.posts) < at_least and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.5)
    return [path.split("?")[0] for path, _ in page.posts]


@pytest.mark.parametrize(("width", "height"), [(844, 390), (667, 375)])
def test_a_tap_shows_the_card_large_and_play_posts_once(
    page: TouchPage, width: int, height: int
) -> None:
    page.screen(width, height)
    page.open(f"{GAME_PATH}?touch-ui=1")
    page.tap(LAND)
    page.wait(f"!!{VIEW}")
    left, top, right, bottom = page.js(
        f"(() => {{ const r = {VIEW}.getBoundingClientRect();"
        " return [r.left, r.top, r.right, r.bottom]; })()"
    )
    assert min(left, top) >= 0 and right <= width and bottom <= height
    assert abs((left + right) - width) <= 2 and abs((top + bottom) - height) <= 2
    assert page.js(f"{VIEW}.querySelector('.card-view-card').offsetWidth") >= 200
    assert page.js(f"{VIEW}.querySelector('button.option').offsetHeight") >= 44
    page.tap(PLAY)
    assert _posts(page, 1) == [f"/api/games/{GAME_ID}/actions/play-land"]


def test_a_tap_beside_the_card_view_only_closes_it(page: TouchPage) -> None:
    page.screen(844, 390)
    page.open(f"{GAME_PATH}?touch-ui=1")
    page.tap(LAND)
    page.wait(f"!!{VIEW}")
    # on the Panel button, which would open the Panel if the tap got through
    _finger(page, *_middle(page, "#drawer-toggle"))
    page.wait(f"!{VIEW}")
    assert not page.js("document.querySelector('#game').classList.contains('drawer-open')")
    assert _posts(page) == []


def test_the_tap_that_closes_the_card_view_focuses_nothing_under_it(page: TouchPage) -> None:
    page.screen(844, 390)
    page.open(f"{GAME_PATH}?touch-ui=1")
    page.js(
        "document.querySelector('#game').insertAdjacentHTML('beforeend',"
        " '<input id=under style=\"position:fixed;left:0;top:0;width:60px;height:60px;"
        "z-index:56\">')"
    )
    page.tap(LAND)
    page.wait(f"!!{VIEW}")
    _finger(page, *_middle(page, "#under"))
    page.wait(f"!{VIEW}")
    time.sleep(0.5)
    assert page.js("document.activeElement.id") != "under"


def test_a_held_card_stays_and_the_next_tap_only_closes_it(page: TouchPage) -> None:
    page.screen(844, 390)
    page.open(f"{GAME_PATH}?touch-ui=1")
    x, y = _middle(page, LAND)
    _finger(page, x, y, held=0.8)
    time.sleep(1.0)
    assert page.js(ZOOM)
    assert not page.js(f"!!{VIEW}")
    _finger(page, x, y)
    page.wait(f"!({ZOOM})")
    assert not page.js(f"!!{VIEW}")
    assert _posts(page) == []


def test_a_target_is_chosen_by_one_tap(page: TouchPage, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _crowded_state()
    state["priority_holder"] = state["you"]
    state["pending_decision"] = {
        "kind": "choose_targets",
        "player": "alice",
        "prompt": "Choose a target",
        "targets": [{"kind": "card", "id": "bob-c4"}],
        "target_minimum": 1,
        "target_maximum": 1,
    }
    monkeypatch.setitem(harness._READS, f"/api/games/{GAME_ID}", state)
    page.screen(844, 390)
    page.open(f"{GAME_PATH}?touch-ui=1")
    card = "#mtg-board .card[data-card-id='bob-c4']"
    page.tap(card)
    page.wait(f'document.querySelector("{card}").classList.contains("chosen")')
    assert not page.js(f"!!{VIEW}")
    assert _posts(page) == []
