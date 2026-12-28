"""The board on a phone or tablet held upright: every row is in reach without
sideways scrolling, full rows break in two, and Pass, Pass until and Panel are
a bar along the bottom.
"""

from __future__ import annotations

import json

import pytest
from test_ui_viewport_layout import _crowded_state
from touch_page import _READS, GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401
from ui_node import requires_node, run_module

_SIZES = [(390, 844), (430, 932), (820, 1180)]
_SETTLED = "new Promise((done) => setTimeout(() => requestAnimationFrame(() => done(true)), 300))"
_BAR = [
    '#rail-pass button[data-testid="pass"]',
    '#rail-pass button[data-testid="pass-until"]',
    "#drawer-toggle",
]


def _open(page: TouchPage, width: int, height: int) -> None:
    page.screen(width, height)
    page.open(f"{GAME_PATH}?touch-ui=1")
    page.wait("[...document.styleSheets].some((s) => s.href?.endsWith('touch/board.css'))")
    page.wait(f"!!document.querySelector({json.dumps(_BAR[1])})")
    page.js(_SETTLED)


def _boxes(page: TouchPage, selectors: list[str]) -> list[dict[str, float]]:
    return page.js(
        f"{json.dumps(selectors)}.map((s) => document.querySelector(s).getBoundingClientRect()"
        ".toJSON())"
    )


@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_a_crowded_board_fits_upright(
    touch_page: TouchPage,  # noqa: F811
    width: int,
    height: int,
) -> None:
    _open(touch_page, width, height)
    assert (
        touch_page.js("getComputedStyle(document.querySelector('#rotate-overlay')).display")
        == "none"
    )
    rows = "#my-hand, #my-battlefield, #opp-battlefield, #my-lands-cards, #opp-lands-cards"
    for name, count, narrowest, sideways, cut in touch_page.js(
        f"[...document.querySelectorAll('{rows}')].map((row) => {{"
        " const box = row.getBoundingClientRect();"
        " const cards = [...row.querySelectorAll('.card')];"
        " return [row.id, cards.length,"
        " Math.min(...cards.map((c) => Math.min(c.offsetWidth, c.offsetHeight))),"
        " row.scrollWidth - row.clientWidth,"
        " cards.filter((c) => c.getBoundingClientRect().bottom > box.bottom + 1).length]; })"
    ):
        assert count >= 7, name
        assert narrowest >= 40, (name, narrowest)
        assert sideways <= 0 and cut == 0, (name, sideways, cut)
    assert touch_page.js(
        "(() => { const b = document.querySelector('#mtg-board');"
        " return b.scrollHeight <= b.clientHeight && scrollX + scrollY === 0; })()"
    )


@pytest.mark.parametrize("inset", [0, 34])
@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_the_bottom_bar_covers_no_card(
    touch_page: TouchPage,  # noqa: F811
    width: int,
    height: int,
    inset: int,
) -> None:
    _open(touch_page, width, height)
    # the home indicator of a notched phone
    touch_page.js(f"document.documentElement.style.setProperty('--safe-bottom', '{inset}px')")
    touch_page.js(_SETTLED)
    bar = _boxes(touch_page, _BAR)
    (board, more) = _boxes(touch_page, ["#mtg-board", "#more-toggle"])
    for left, right in zip(bar, bar[1:], strict=False):
        assert left["right"] <= right["left"]
    for box in bar:
        assert box["height"] >= 44 and box["width"] >= 44
        assert box["top"] >= board["bottom"]
        assert box["bottom"] == pytest.approx(height - inset - 4, abs=0.5)
    assert more["right"] == width - 8 and more["top"] == 0

    touch_page.tap("#drawer-toggle")
    touch_page.wait("document.querySelector('#game').classList.contains('drawer-open')")
    touch_page.js(_SETTLED)
    (drawer,) = _boxes(touch_page, ["#drawer"])
    assert (drawer["left"], drawer["right"]) == (0, width)
    assert drawer["bottom"] <= min(box["top"] for box in bar)


def test_turning_the_device_keeps_the_game_and_the_question(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    question = {
        "generation": 1,
        "kind": "may",
        "player": "alice",
        "prompt": "Draw a card?",
        "source": "Rhystic Study",
        "source_card_id": "alice-c5",
        "cards": [],
        "targets": [],
        "affirmative_is_legal": True,
    }
    state = {**_crowded_state(), "priority_holder": "alice", "pending_decision": question}
    monkeypatch.setitem(_READS, f"/api/games/{GAME_ID}", state)
    touch_page.screen(390, 844)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    asked = "!document.querySelector('#decision-popover').hidden"
    wrapped = "!!document.querySelector('#my-battlefield.two-lines')"
    touch_page.wait(f"{asked} && {wrapped}")
    touch_page.js("window.__kept = true")
    touch_page.screen(844, 390)
    touch_page.wait(f"!({wrapped})")
    assert touch_page.js(f"window.__kept && {asked}")
    touch_page.screen(390, 844)
    touch_page.wait(wrapped)
    assert touch_page.js(f"window.__kept && {asked}")


@requires_node
def test_two_lines_only_when_they_draw_larger_cards() -> None:
    fits = run_module(
        "fit.js",
        "args.map((row) => m.fitCardWidthLines(row))",
        args=[
            # eight creatures, two tapped, on a 390px phone
            {
                "width": 376,
                "height": 156,
                "count": 8,
                "tapped": 2,
                "gap": 3,
                "lineGap": 3,
                "floor": 40,
            },
            # two lines would fall under the floor, so one stays
            {
                "width": 376,
                "height": 71,
                "count": 7,
                "tapped": 3,
                "gap": 3,
                "lineGap": 3,
                "floor": 40,
            },
            # a row with room stays in one line
            {"width": 376, "height": 156, "count": 3, "gap": 3, "lineGap": 3, "floor": 40},
        ],
    )
    assert [fit["lines"] for fit in fits] == [2, 1, 1]
    assert fits[0]["cardWidth"] == 54
    assert fits[1] == {"cardWidth": 43, "scroll": False, "lines": 1}
