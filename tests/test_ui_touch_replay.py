"""The replay on a phone or tablet: the buttons and the slider cover no card
and no other control, sideways and upright, and both work by touch.
"""

from __future__ import annotations

import json

import pytest
from touch_page import _READS, GAME_ID, TouchPage, touch_page  # noqa: F401 - a fixture

_SIZES = [(844, 390), (667, 375), (390, 844), (820, 1180)]
_STEPS = 5
_SETTLED = "new Promise((done) => setTimeout(() => requestAnimationFrame(() => done(true)), 300))"
_EIGHT_BEARS = "document.querySelectorAll('#my-battlefield .perm-stack').length === 8"


def _printing(name: str, type_line: str, mana_cost: str) -> dict:
    card = {"type_line": type_line, "mana_cost": mana_cost}
    return {"requested": name, "card": card, "images": {}}


def _review() -> dict:
    seats = ["alice", "claude"]
    board = [
        f"{seat}: {card}"
        for seat in seats
        for card in ["Grizzly Bears [2/2]"] * 8 + ["Mountain"] * 7
    ]
    snapshot = {
        "life": dict.fromkeys(seats, 20),
        "pools": {seat: {} for seat in seats},
        "battlefield": board,
        "hands": {seat: ["Lightning Bolt"] * 7 for seat in seats},
        "stack": [],
        "graveyards": {seat: [] for seat in seats},
        "exile": [],
        "combat": [],
    }
    entries = [
        {
            "seq": seq,
            "ts": f"2026-09-08T20:{seq:02d}:00+00:00",
            "action": "cast",
            "turn": 4,
            "step": "precombat_main",
            "phase": "precombat_main",
            "detail": {"player": "claude", "card": "Grizzly Bears", "allowed": True},
            "reasoning": None,
            "snapshot": snapshot,
            "active_player": "claude",
            "priority_holder": "claude",
        }
        for seq in range(1, _STEPS + 1)
    ]
    return {
        "game_id": GAME_ID,
        "players": seats,
        "viewer": "alice",
        "is_over": True,
        "winner": "claude",
        "declarations": [],
        "exact_frames": [],
        "entries": entries,
    }


def _position(step: int) -> str:
    return f"document.querySelector('.replay-position')?.textContent === '{step} / {_STEPS}'"


@pytest.mark.parametrize("inset", [0, 34])
@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_the_replay_covers_nothing_and_works_by_touch(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
    inset: int,
) -> None:
    monkeypatch.setitem(_READS, f"/api/games/{GAME_ID}/review", _review())
    # without a type and a cost the bears would be drawn as one pile
    bears = _printing("Grizzly Bears", "Creature - Bear", "{1}{G}")
    monkeypatch.setitem(_READS, "/api/cards/Grizzly%20Bears", bears)
    mountain = _printing("Mountain", "Basic Land - Mountain", "")
    monkeypatch.setitem(_READS, "/api/cards/Mountain", mountain)
    touch_page.screen(width, height)
    touch_page.open("/?touch-ui=1", ready="#start-game")
    touch_page.wait("[...document.styleSheets].some((s) => s.href?.endsWith('touch/replay.css'))")
    # the home indicator of a notched phone
    touch_page.js(f"document.documentElement.style.setProperty('--safe-bottom', '{inset}px')")
    # the lobby's Replay button, without a finished game in its table
    touch_page.js(
        "Promise.all([import('/app.js'), import('/render/replay.js')]).then(([app, replay]) =>"
        f" replay.mountReplay(document, app.store, {{}}).open({json.dumps({'gameId': GAME_ID})}))"
    )
    touch_page.wait("!!document.querySelector('#my-hand .card')")
    touch_page.tap(".replay-play-pause")
    touch_page.wait(_EIGHT_BEARS)
    touch_page.js(_SETTLED)

    covered = touch_page.js(
        "(() => { const box = (e) => e.getBoundingClientRect();"
        " const meet = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5"
        " && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;"
        " const controls = [...document.querySelectorAll("
        "'.replay-buttons button, .replay-line, #drawer-toggle')];"
        " const cards = [...document.querySelectorAll('#mtg-board, #mtg-board .card')];"
        " return controls.flatMap((a, i) => [...controls.slice(i + 1), ...cards]"
        " .filter((b) => meet(box(a), box(b)))"
        " .map((b) => `${a.className || a.id} on ${b.className || b.id}`)"
        " .concat(box(a).left >= 0 && box(a).right <= innerWidth && box(a).top >= 0"
        f" && box(a).bottom <= innerHeight - {inset}"
        " ? [] : [`${a.className} off screen`])); })()"
    )
    assert covered == []

    touch_page.tap(".replay-step-forward")
    touch_page.wait(_position(2))
    # the middle of the slider is the middle step
    touch_page.tap(".replay-scrubber")
    touch_page.wait(_position(3))
