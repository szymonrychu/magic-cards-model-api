"""The page on phone and tablet screens, with a real touch emulation
(`tests/touch_page.py`), and that a visitor who did not ask for the touch
layout, or has a mouse, gets today's page.
"""

from __future__ import annotations

import pytest
from touch_page import GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture

SIZES = [(844, 390), (932, 430), (667, 375), (390, 844), (1180, 820), (820, 1180)]

_COARSE = "matchMedia('(pointer: coarse)').matches"
_LINKS = "[...document.querySelectorAll('link[data-touch]')].map((l) => l.media)"
_REQUESTED = (
    "performance.getEntriesByType('resource')"
    ".filter((e) => new URL(e.name).pathname.includes('/touch/')).length"
)
_TOUCH_UI = "import(new URL('touch.js', document.baseURI).href).then((m) => m.touchUi())"


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_a_touch_screen_is_coarse_and_the_game_never_scrolls(
    touch_page: TouchPage,  # noqa: F811
    width: int,
    height: int,
) -> None:
    touch_page.screen(width, height)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    assert touch_page.js(_COARSE)
    assert touch_page.js(_TOUCH_UI)
    assert touch_page.js(_LINKS) == ["(pointer: coarse)"] * 5
    # also shows that the off state's count below can see these requests
    touch_page.wait(f"{_REQUESTED} === 5")
    # a page too big for a phone widens its layout viewport with it
    assert touch_page.js("[innerWidth, innerHeight]") == [width, height]
    assert touch_page.js("(scrollTo(1e5, 1e5), [scrollX, scrollY])") == [0, 0]


def test_a_tap_opens_the_panel(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(844, 390)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    touch_page.tap("#drawer-toggle")
    touch_page.wait("document.querySelector('#game').classList.contains('drawer-open')")


def test_a_phone_that_did_not_ask_gets_todays_page(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(844, 390)
    touch_page.open(GAME_PATH)
    assert touch_page.js(_COARSE)
    assert not touch_page.js(_TOUCH_UI)
    assert touch_page.js(_LINKS) == ["not all"] * 5
    assert touch_page.js(_REQUESTED) == 0


def test_a_desktop_that_asked_gets_todays_page(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(1280, 800, touch=False)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    assert not touch_page.js(_COARSE)
    assert not touch_page.js(_TOUCH_UI)
    assert not touch_page.js(f"{_LINKS}.some((media) => matchMedia(media).matches)")
