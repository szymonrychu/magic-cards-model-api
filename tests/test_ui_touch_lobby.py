"""The lobby on a phone, upright and sideways (`tests/touch_page.py`)."""

from __future__ import annotations

import json

import pytest
from touch_page import _READS, TouchPage, touch_page  # noqa: F401 - a fixture

SIZES = [(390, 844), (844, 390)]
LOBBY = "/?touch-ui=1"
DECK = "4 Lightning Bolt\n20 Mountain"
GAME = {
    "game_id": "1" * 32,
    "players": ["you", "claude"],
    "turn_number": 3,
    "phase": "precombat_main",
    "is_over": False,
    "agents": {"claude": {"model": "opus", "effort": "max"}},
    "seats": {"you": "u1", "claude": "u2"},
}


def _inside_screen(page: TouchPage, selector: str) -> bool:
    """Wholly on screen and on top at its middle, without scrolling."""
    return page.js(
        f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
        " const r = e.getBoundingClientRect();"
        " const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);"
        " return r.height > 0 && r.left >= 0 && r.top >= 0 && r.right <= innerWidth"
        " && r.bottom <= innerHeight && e.contains(top); })()"
    )


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_start_and_open_are_on_screen(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    monkeypatch.setitem(_READS, "/api/lobby/games", {"games": [GAME]})
    touch_page.screen(width, height)
    touch_page.open(LOBBY, ready="#games-tbody button")
    assert touch_page.js("innerWidth") == width
    assert touch_page.js("scrollY") == 0
    assert _inside_screen(touch_page, "#start-game")
    assert not touch_page.js("document.querySelector('#picker-you details').open")
    touch_page.js("document.querySelector('#games-tbody button').scrollIntoView({block: 'center'})")
    assert _inside_screen(touch_page, "#games-tbody button")


def test_a_pasted_deck_survives_a_reload(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(390, 844)
    touch_page.open(LOBBY, ready="#you-paste")
    touch_page.js(
        "Object.defineProperty(navigator, 'clipboard', {configurable: true,"
        f" value: {{readText: async () => {json.dumps(DECK)}}}}})"
    )
    touch_page.js("document.querySelector('#you-paste').scrollIntoView({block: 'center'})")
    touch_page.tap("#you-paste")
    touch_page.wait(f"document.querySelector('#you-text').value === {json.dumps(DECK)}")
    touch_page.js("window.__old = true")
    touch_page.command("Page.reload")
    touch_page.wait("!window.__old && !!document.querySelector('#you-paste')")
    assert touch_page.js("document.querySelector('#you-text').value") == DECK


def test_a_refused_clipboard_opens_the_field(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(390, 844)
    touch_page.open(LOBBY, ready="#you-paste")
    touch_page.js(
        "Object.defineProperty(navigator, 'clipboard', {configurable: true,"
        " value: {readText: async () => { throw new Error('refused'); }}})"
    )
    touch_page.js("document.querySelector('#you-paste').scrollIntoView({block: 'center'})")
    touch_page.tap("#you-paste")
    touch_page.wait("document.activeElement.id === 'you-text'")
    assert touch_page.js("document.querySelector('#picker-you details').open")


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_the_wait_popup_and_the_error_can_be_used(
    touch_page: TouchPage,  # noqa: F811
    width: int,
    height: int,
) -> None:
    touch_page.screen(width, height)
    touch_page.open(LOBBY, ready="#you-paste")
    # both decks pass the check, then there is no free place
    touch_page.js(
        "(() => { const real = window.fetch; const answer = (status, body) =>"
        " new Response(JSON.stringify(body), {status});"
        " window.fetch = async (url, options) => {"
        " if (options?.method !== 'POST') return real(url, options);"
        " if (String(url).includes('validate'))"
        " return answer(200, {valid: true, errors: [], warnings: []});"
        " return answer(409, {detail:"
        " {reason: 'full', minutes: 5, running: 3, places: 3}}); };"
        " for (const id of ['#you-text', '#ai-text'])"
        " document.querySelector(id).value = '60 Mountain'; })()"
    )
    touch_page.tap("#start-game")
    touch_page.wait("!document.querySelector('#wait-popup').hidden")
    assert _inside_screen(touch_page, "#wait-close")
    touch_page.tap("#wait-close")
    touch_page.wait("document.querySelector('#wait-popup').hidden")
    touch_page.js("document.querySelector('#start-error').textContent = 'no such deck'")
    assert _inside_screen(touch_page, "#start-error")


def test_a_phone_that_did_not_ask_gets_todays_lobby(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(_READS, "/api/lobby/games", {"games": [GAME]})
    touch_page.screen(390, 844)
    touch_page.open("/", ready="#games-tbody button")
    assert not touch_page.js("!!document.querySelector('#lobby details, #you-paste')")
