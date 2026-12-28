"""The touch layout's controls (`ui/touch/controls.css`, the More list of
`ui/render/touch_shell.js`): big enough for a finger, apart, and working by
real taps.
"""

from __future__ import annotations

import json
import time

import pytest
from touch_page import GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture

_PASS = '#rail-pass button[data-testid="pass"]'
_PASS_UNTIL = '#rail-pass button[data-testid="pass-until"]'
_RAIL = ["#more-toggle", _PASS, _PASS_UNTIL, "#drawer-toggle"]
_ENTRIES = ["#fullscreen-toggle", "#report-problem", "#leave-game", "#concede-slot button"]
_LIST_OPEN = "!document.querySelector('#more-list').hidden"


def _open(page: TouchPage, width: int = 844, height: int = 390) -> None:
    page.screen(width, height)
    page.open(f"{GAME_PATH}?touch-ui=1")
    # upright the Panel button is part of the bar along the bottom
    button = "48px" if height > width else "56px"
    page.wait(f"getComputedStyle(document.querySelector('#drawer-toggle')).height === '{button}'")
    page.wait(f"!!document.querySelector({json.dumps(_PASS_UNTIL)})")


def _boxes(page: TouchPage, selectors: list[str]) -> list[dict[str, float]]:
    return page.js(
        f"{json.dumps(selectors)}.map((s) => document.querySelector(s).getBoundingClientRect()"
        ".toJSON())"
    )


def _assert_apart_and_on_screen(boxes: list[dict[str, float]], width: int, height: int) -> None:
    for i, a in enumerate(boxes):
        assert a["left"] >= 0 and a["top"] >= 0, a
        assert a["right"] <= width and a["bottom"] <= height, a
        for b in boxes[i + 1 :]:
            assert (
                a["right"] <= b["left"]
                or b["right"] <= a["left"]
                or a["bottom"] <= b["top"]
                or b["bottom"] <= a["top"]
            ), (a, b)


@pytest.mark.parametrize(("width", "height"), [(844, 390), (667, 375), (390, 844)])
def test_the_controls_are_finger_sized_and_apart(
    touch_page: TouchPage,  # noqa: F811
    width: int,
    height: int,
) -> None:
    _open(touch_page, width, height)
    rail = _boxes(touch_page, _RAIL)
    assert all(box["width"] >= 44 and box["height"] >= 44 for box in rail), rail
    _assert_apart_and_on_screen([*rail, *_boxes(touch_page, ["#phase-track"])], width, height)
    _, pass_box, until_box, _ = rail
    # a column beside the board sideways, a bar along the bottom upright
    gap = (
        until_box["left"] - pass_box["right"]
        if height > width
        else until_box["top"] - pass_box["bottom"]
    )
    assert gap == pytest.approx(16, abs=0.5)
    background = "getComputedStyle(document.querySelector({})).backgroundColor"
    assert touch_page.js(background.format(json.dumps(_PASS_UNTIL))) == "rgba(0, 0, 0, 0)"
    assert touch_page.js(background.format(json.dumps(_PASS))) != "rgba(0, 0, 0, 0)"
    assert touch_page.js(
        "[...document.querySelectorAll('#phase-track li, input, select, textarea')]"
        ".every((e) => parseFloat(getComputedStyle(e).fontSize)"
        " === (e.tagName === 'LI' ? 13 : 16))"
    )


def test_more_ends_the_top_line_upright_and_tops_the_rail_sideways(
    touch_page: TouchPage,  # noqa: F811
) -> None:
    _open(touch_page, 390, 844)
    (more, track) = _boxes(touch_page, ["#more-toggle", "#phase-track"])
    assert more["top"] == 0 and track["right"] <= more["left"]
    _open(touch_page)
    (more, track) = _boxes(touch_page, ["#more-toggle", "#phase-track"])
    assert track["bottom"] <= more["top"] and more["right"] == 836


def test_the_open_list_holds_the_four_entries(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page, 667, 375)
    assert not touch_page.js(_LIST_OPEN)
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    entries = _boxes(touch_page, _ENTRIES)
    assert all(box["width"] >= 44 and box["height"] >= 44 for box in entries), entries
    _assert_apart_and_on_screen([*entries, *_boxes(touch_page, _RAIL)], 667, 375)
    touch_page.tap("#more-toggle")
    touch_page.wait(f"!({_LIST_OPEN})")


def test_a_tap_beside_the_list_only_closes_it(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page)
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    touch_page.tap("#drawer-toggle")
    touch_page.wait(f"!({_LIST_OPEN})")
    assert not touch_page.js("document.querySelector('#game').classList.contains('drawer-open')")


def test_concede_needs_two_taps(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page)
    touch_page.posts.clear()
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    touch_page.tap("#concede-slot button")
    touch_page.wait("!!document.querySelector('#concede-slot button.armed')")
    assert touch_page.js(_LIST_OPEN)
    assert not [path for path, _ in touch_page.posts if path.endswith("/concede")]
    touch_page.tap("#concede-slot button")
    touch_page.wait(f"!({_LIST_OPEN})")
    # the request leaves after the tap, so wait for the server to have it
    deadline = time.monotonic() + 30
    while not [path for path, _ in touch_page.posts if path.endswith("/concede")]:
        assert time.monotonic() < deadline, touch_page.posts
        time.sleep(0.05)


def test_closing_the_list_disarms_concede(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page)
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    touch_page.tap("#concede-slot button")
    touch_page.wait("!!document.querySelector('#concede-slot button.armed')")
    touch_page.tap("#more-toggle")
    touch_page.wait(f"!({_LIST_OPEN})")
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    touch_page.wait("!document.querySelector('#concede-slot button.armed')")


@pytest.mark.parametrize(
    ("entry", "done"),
    [
        ("#report-problem", "!!document.querySelector('#modal textarea')"),
        ("#leave-game", "location.pathname === '/'"),
        ("#fullscreen-toggle", "window.__askedFullscreen === true"),
    ],
)
def test_an_entry_works_and_closes_the_list(
    touch_page: TouchPage,  # noqa: F811
    entry: str,
    done: str,
) -> None:
    _open(touch_page)
    # only record the request: real fullscreen would outlast this test
    touch_page.js(
        "void (document.documentElement.requestFullscreen = () => {"
        " window.__askedFullscreen = true; return Promise.resolve(); })"
    )
    touch_page.tap("#more-toggle")
    touch_page.wait(_LIST_OPEN)
    touch_page.tap(entry)
    touch_page.wait(done)
    touch_page.wait("document.querySelector('#more-list')?.hidden !== false")


def test_without_the_touch_layout_the_top_line_keeps_its_buttons(
    touch_page: TouchPage,  # noqa: F811
) -> None:
    touch_page.screen(844, 390)
    touch_page.open(GAME_PATH)
    assert touch_page.js("!document.querySelector('#more-toggle, #more-list')")
    assert touch_page.js(
        "['#fullscreen-toggle', '#concede-slot', '#report-problem', '#leave-game']"
        ".every((s) => document.querySelector(s).parentElement.id === 'game-toolbar')"
    )
