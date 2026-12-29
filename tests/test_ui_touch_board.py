"""The board on a phone held sideways: the opponent's hand is a strip unless
there is something to read in it, the stack floats, and the player boxes are
symbols and large zone buttons.
"""

from __future__ import annotations

import pytest
from test_ui_viewport_layout import _card, _crowded_state
from touch_page import _READS, GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401
from ui_node import requires_node, run_module

_STATE = f"/api/games/{GAME_ID}"
_SETTLED = "new Promise((done) => setTimeout(() => requestAnimationFrame(() => done(true)), 300))"
_CARD_PLACES = (
    "[...document.querySelectorAll('#mtg-board .card, #mtg-board .card-back')]"
    ".filter((c) => !c.closest('#stack-row'))"
    ".map((c) => { const r = c.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })"
)


def _open(page: TouchPage) -> None:
    page.screen(844, 390)
    page.open(GAME_PATH)
    # the touch styles may arrive after the board was first fitted
    page.wait("[...document.styleSheets].some((s) => s.href?.endsWith('touch/board.css'))")
    page.js(_SETTLED)


def _widths(page: TouchPage, selector: str) -> list[float]:
    return page.js(f"[...document.querySelectorAll('{selector}')].map((c) => c.offsetWidth)")


def test_the_cards_of_a_crowded_board_are_large_enough(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page)
    assert min(_widths(touch_page, "#my-hand .card")) >= 60
    for row in ("#my-battlefield", "#opp-battlefield"):
        assert min(_widths(touch_page, f"{row} .card:not(.tapped)")) >= 38
    assert touch_page.js("document.querySelector('#opp-hand').offsetHeight") <= 16
    assert touch_page.js(
        "(() => { const b = document.querySelector('#mtg-board');"
        " return b.scrollHeight <= b.clientHeight; })()"
    )


def test_the_stack_floats_and_no_card_moves_when_a_spell_arrives(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(_READS, _STATE, {**_crowded_state(), "stack": []})
    _open(touch_page)
    assert touch_page.js("document.querySelector('#stack-row').offsetHeight") == 0
    before = touch_page.js(_CARD_PLACES)

    monkeypatch.setitem(_READS, _STATE, _crowded_state())
    touch_page.wait("!!document.querySelector('#stack-row .card')")
    touch_page.js(_SETTLED)
    assert touch_page.js(_CARD_PLACES) == before
    # the spell itself is on top where it stands, so it can be tapped as a target
    assert touch_page.js(
        "(() => { const c = document.querySelector('#stack-row .card');"
        " const r = c.getBoundingClientRect();"
        " return c.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })()"
    )


def test_a_known_card_gives_the_opponents_hand_a_row(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    known = {"hand": [_card("bob-k0", "bob", "Instant", "hand")], "library": [], "sideboard": []}
    monkeypatch.setitem(_READS, _STATE, {**_crowded_state(), "known_cards": {"alice": known}})
    _open(touch_page)
    height = touch_page.js("document.querySelector('#opp-hand .card--known').offsetHeight")
    assert height >= 38
    assert touch_page.js("document.querySelector('#opp-hand').offsetHeight") >= height


def test_the_player_box_is_symbols_and_tappable_zones(touch_page: TouchPage) -> None:  # noqa: F811
    _open(touch_page)
    zones = touch_page.js(
        "[...document.querySelectorAll('#my-badge .zone-count')].map((b) =>"
        " [b.textContent, b.getAttribute('aria-label'), b.offsetWidth,"
        " parseFloat(getComputedStyle(b).fontSize)])"
    )
    assert len(zones) == 3
    for text, label, width, font in zones:
        assert text.isdigit()
        assert label.endswith(f" {text}")
        assert width >= 44
        assert font >= 12
    assert touch_page.js(
        "[...document.querySelectorAll('.player-badge')]"
        ".every((b) => b.scrollHeight <= b.clientHeight)"
    )
    ring = "getComputedStyle(document.querySelector('.player-badge.active'), '::after')"
    assert touch_page.js(f"{ring}.borderTopWidth") == "3px"

    touch_page.tap("#my-badge .zone-graveyard")
    touch_page.wait("!document.querySelector('#zone-viewer').hidden")


@pytest.mark.parametrize("inset", ["0px", "21px"])
def test_the_player_box_holds_everything_in_the_shortest_row(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    inset: str,
) -> None:
    # a known card in the opponent's hand takes a row, and the home indicator of
    # a notched phone takes height: the land rows are then at their shortest
    tops = [
        {
            "index_from_top": 0,
            "source": "Opt",
            "card": {**_card(f"{seat}-top", seat, "Instant", "library"), "name": "Lightning Bolt"},
        }
        for seat in ("alice", "bob")
    ]
    hand = [_card("bob-k0", "bob", "Instant", "hand")]
    known = {"hand": hand, "library": tops, "sideboard": []}
    monkeypatch.setitem(_READS, _STATE, {**_crowded_state(), "known_cards": {"alice": known}})
    _open(touch_page)
    touch_page.js(f"document.documentElement.style.setProperty('--safe-bottom', '{inset}')")
    touch_page.js(_SETTLED)
    # the mark of a player targeted twice is added and measured in one step,
    # before the next poll removes it
    boxes = touch_page.js(
        "[...document.querySelectorAll('.player-badge')].map((b) => {"
        " const mark = b.appendChild(document.createElement('span'));"
        " mark.className = 'held-count'; mark.textContent = 'x2';"
        " const top = b.querySelector('.known-top');"
        " const fits = [b.scrollHeight <= b.clientHeight, top.offsetHeight <= 14,"
        " top.scrollWidth <= top.clientWidth,"
        " mark.getBoundingClientRect().bottom <= b.getBoundingClientRect().bottom];"
        " mark.remove();"
        " return [fits, b.clientHeight, [...b.querySelectorAll('.zone-count')]"
        ".map((z) => [z.offsetWidth, z.offsetHeight])]; })"
    )
    for fits, height, zones in boxes:
        assert fits == [True, True, True, True]
        for wide, high in zones:
            assert wide >= 44
            # as tall as the box
            assert high >= height - 1


def test_floating_mana_stands_whole_beside_the_counts(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _crowded_state()
    for player in state["players"]:
        player["mana_pool"] = {"floating": {"W": 2, "U": 1, "B": 1, "R": 3}}
    monkeypatch.setitem(_READS, _STATE, state)
    _open(touch_page)
    boxes = touch_page.js(
        "[...document.querySelectorAll('.player-badge')].map((b) => {"
        " const counts = b.querySelector('.badge-counts');"
        " const pool = b.querySelector('.badge-pool');"
        " return [b.querySelectorAll('.pool-group').length,"
        " counts.scrollWidth <= counts.clientWidth,"
        " counts.getBoundingClientRect().right <= pool.getBoundingClientRect().left,"
        " pool.scrollWidth <= pool.clientWidth, b.scrollHeight <= b.clientHeight]; })"
    )
    assert boxes == [[4, True, True, True, True]] * 2


@requires_node
def test_a_floating_row_and_a_strip_are_no_card_rows() -> None:
    floor = run_module(
        "render/board.js",
        """
        const row = (position, flexGrow, offsetHeight) =>
          ({ position, flexGrow, offsetHeight, clientHeight: offsetHeight });
        globalThis.getComputedStyle = (el) => el;
        const rows = [row("static", "1", 100), row("static", "1", 100)];
        const stack = row("absolute", "1", 100);
        const strip = row("static", "0", 14);
        const board = { clientHeight: 126, children: [strip, stack, ...rows] };
        m.fitBoardFloor(board, [strip, stack, ...rows].map((el) => [el, 0]));
        """,
    )
    # (126 - 14) / 2 rows = 56px high, so 40px wide
    assert floor == 40


_SCREENS = [(390, 664, True), (844, 340, True), (1280, 800, False)]
_LONG = [f"Ulamog, the Ceaseless Hunger {n}" for n in range(5)]


def _cast(
    page: TouchPage,
    monkeypatch: pytest.MonkeyPatch,
    screen: tuple[int, int, bool],
    targets: list[str],
    x_value: int = 2,
) -> None:
    """The crowded board with one spell on the stack, on this screen."""
    spell = _card("s1", "alice", "Instant", "stack", x_value=x_value, targets=targets)
    monkeypatch.setitem(_READS, _STATE, {**_crowded_state(), "stack": [spell]})
    width, height, touch = screen
    page.screen(width, height, touch=touch)
    page.open(GAME_PATH, ready="#stack-row .card")
    if touch:
        page.wait("[...document.styleSheets].some((s) => s.href?.endsWith('board.css'))")
    page.js(_SETTLED)


@pytest.mark.parametrize("long", [False, True])
@pytest.mark.parametrize("screen", _SCREENS)
def test_the_stack_stands_on_a_panel_with_its_whole_caption(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    screen: tuple[int, int, bool],
    long: bool,
) -> None:
    targets = _LONG if long else ["you", "Thought-Knot Seer"]
    _cast(touch_page, monkeypatch, screen, targets, x_value=12 if long else 2)
    panel, border, hidden, inside = touch_page.js(
        "(() => { const p = document.querySelector('#stack-row > .stack-object');"
        " const c = p.querySelector('.stack-caption');"
        " const row = p.parentElement.getBoundingClientRect(), r = p.getBoundingClientRect();"
        " const style = getComputedStyle(p), over = c.scrollHeight - c.clientHeight;"
        " c.scrollTop = c.scrollHeight;"
        " const unreached = c.scrollWidth - c.clientWidth + over - c.scrollTop;"
        " const scrolls = getComputedStyle(c).overflowY === 'auto';"
        " return [style.backgroundColor, parseFloat(style.borderTopWidth),"
        " unreached > 1 || (over > 1 && !scrolls) || c.getBoundingClientRect().bottom > r.bottom"
        " ? 'unreachable' : over > 0 ? 'scrolls' : 'whole',"
        " r.top >= row.top && r.bottom <= row.bottom + 1"
        " && r.left >= row.left && r.right <= row.right]; })()"
    )
    assert panel == "rgb(24, 29, 39)" and border == 2  # opaque --bg-raised
    assert hidden == ("scrolls" if long else "whole") and inside


@pytest.mark.parametrize(
    "screen", [(375, 553, True), (390, 664, True), (390, 844, True), (844, 340, True)]
)
def test_the_stack_panel_leaves_every_permanent_tappable(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    screen: tuple[int, int, bool],
) -> None:
    _cast(touch_page, monkeypatch, screen, ["you", "Thought-Knot Seer"])
    # the share of each permanent that a finger reaches, sampled on a grid
    assert (
        touch_page.js(
            "Math.min(...[...document.querySelectorAll("
            "'#mtg-board .fit-row:not(#stack-row, #my-hand) .card')].map((c) => {"
            " const r = c.getBoundingClientRect(); let hit = 0;"
            " for (let i = 0; i < 100; i++) hit += c.contains(document.elementFromPoint("
            "r.x + r.width * (i % 10 + 0.5) / 10, r.y + r.height * ((i / 10 | 0) + 0.5) / 10));"
            " return hit; }))"
        )
        >= 40
    )
