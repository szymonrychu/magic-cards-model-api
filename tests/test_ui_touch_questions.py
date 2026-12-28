"""Questions on a touch screen: the low bar for a small question and a cast,
and the decision window that fills a phone.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
import touch_page as harness
from test_ui_viewport_layout import _card, _crowded_state
from touch_page import GAME_ID, GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture
from ui_node import run_module

GAME = f"/api/games/{GAME_ID}"
PANEL_OPEN = "document.querySelector('#game').classList.contains('drawer-open')"
WINDOW = "#decision-window"
CONFIRM = '#question-bar [data-testid="decision-confirm"]'
TOGGLE = "#decision-window-minimize"

_SMALL = """
(async () => {
  const load = (file) => import(new URL(file, pathToFileURL(ui)));
  globalThis.window = {
    location: { search: "?touch-ui=1" },
    matchMedia: () => ({ matches: true }),
  };
  (await load("touch.js")).applyTouchUi(window, { querySelectorAll: () => [] });
  const { promptKey } = await load("drawer.js");
  return kinds.map((kind) => {
    const app = { state: { you: "a", pending_decision: { kind, player: "a" } } };
    return [Boolean(m.popoverSubject({}, app)), promptKey(app) !== null];
  });
})()
"""


def test_on_touch_small_questions_go_to_the_bar() -> None:
    kinds = ["pay_life", "choose_targets", "scry", "declare_attackers"]
    result = run_module("render/decision_popover.js", _SMALL, kinds=kinds, ui=f"{harness.UI}/")
    assert [bar for bar, _ in result] == [True, True, False, False]


def _open(
    page: TouchPage,
    monkeypatch: pytest.MonkeyPatch,
    size: tuple[int, int] = (844, 390),
    **over: Any,
) -> None:
    state = _crowded_state()
    state["priority_holder"] = state["you"]
    state.update(over)
    monkeypatch.setitem(harness._READS, GAME, state)
    page.posts.clear()
    page.screen(*size)
    page.open(f"{GAME_PATH}?touch-ui=1")


def _question(kind: str, **over: Any) -> dict:
    return {"kind": kind, "player": "alice", "prompt": "Answer this", "generation": 1, **over}


def _box(page: TouchPage, selector: str) -> list[float]:
    """left, top, right, bottom, width, height"""
    return page.js(
        f"(() => {{ const r = document.querySelector('{selector}').getBoundingClientRect();"
        " return [r.left, r.top, r.right, r.bottom, r.width, r.height]; })()"
    )


def _answers(page: TouchPage) -> list[str]:
    """The posts of the player's own answer. The page also asks `decide-forced`
    on its own about every such question, so that one is left out."""
    deadline = time.monotonic() + 10
    while True:
        paths = [path.split("?")[0] for path, _ in page.posts]
        answers = [path for path in paths if path != f"{GAME}/decide-forced"]
        if answers or time.monotonic() >= deadline:
            return answers
        time.sleep(0.05)


def test_a_pay_life_question_is_answered_with_the_panel_closed(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _open(touch_page, monkeypatch, pending_decision=_question("pay_life"))
    touch_page.wait(f"!!document.querySelector('{CONFIRM}')")
    assert not touch_page.js(PANEL_OPEN)
    assert _box(touch_page, CONFIRM)[5] >= 44
    bar = _box(touch_page, "#question-bar")
    assert bar[3] <= 390 and bar[1] >= 195
    assert bar[2] <= _box(touch_page, "#drawer-toggle")[0]
    touch_page.tap(CONFIRM)
    assert _answers(touch_page) == [f"{GAME}/decide"]


def test_the_opening_hand_fills_the_screen_and_fits(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pregame = {
        "step": "mulligan",
        "awaiting_mulligan": ["alice"],
        "mulligans_taken": {},
        "cards_to_bottom": {},
        "can_mulligan": {"alice": True},
    }
    _open(touch_page, monkeypatch, pregame=pregame)
    assert _box(touch_page, WINDOW)[:4] == [0, 0, 844, 390]
    fits = touch_page.js(
        "(() => { const body = document.querySelector('#decision-window-body');"
        " const tops = [...body.querySelectorAll('.dw-grid .card')]"
        ".map((c) => c.getBoundingClientRect().top);"
        " return [tops.length, new Set(tops).size, body.scrollHeight - body.clientHeight]; })()"
    )
    assert fits == [7, 1, 0]


def test_show_board_and_back_keeps_the_choice(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hand = [_card(f"d{i}", "alice", "Instant", "hand") for i in range(3)]
    pending = _question(
        "choose_cards",
        cards=[c["id"] for c in hand],
        card_details=hand,
        amount=1,
        exact=True,
    )
    _open(touch_page, monkeypatch, pending_decision=pending)
    pick = '.dw-pick[data-key="d1"]'
    chosen = f"document.querySelector('{pick}').getAttribute('aria-pressed') === 'true'"
    touch_page.tap(pick)
    touch_page.wait(chosen)
    assert touch_page.js(f"document.querySelector('{TOGGLE}').textContent") == "Show board"
    touch_page.tap(TOGGLE)
    touch_page.wait("document.querySelector('#decision-window-body').hidden")
    assert _box(touch_page, WINDOW)[5] <= 80
    assert touch_page.js(f"document.querySelector('{TOGGLE}').textContent") == "Back to the choice"
    touch_page.tap(TOGGLE)
    touch_page.wait("!document.querySelector('#decision-window-body').hidden")
    assert touch_page.js(chosen)


def test_the_order_is_changed_by_buttons(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = _question(
        "order_triggers", cards=["t1", "t2"], card_labels=["Draw a card", "Gain 1 life"]
    )
    _open(touch_page, monkeypatch, pending_decision=pending)
    keys = "[...document.querySelectorAll('.dw-slot')].map((s) => s.dataset.key).join()"
    before = touch_page.js(keys)
    first = before.split(",")[0]
    down = f'.dw-slot[data-key="{first}"] .dw-slot-controls button:nth-child(2)'
    assert min(_box(touch_page, down)[4:]) >= 44
    touch_page.tap(down)
    touch_page.wait(f"{keys} !== '{before}'")


def _cast(page: TouchPage, monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    """A spell of one target, `target`, announced from the hand."""
    state = _crowded_state()
    spell = state["hands"]["alice"][0]
    spell["cast"] = {"targeting": {"targets_anything": True}}
    affordance = {
        "targets_anything": True,
        "understood": True,
        "requirements": [{"phrase": "target creature", "count": 1, "minimum": 1}],
        "candidates": [{"kind": "card", "id": target, "requirements": [0]}],
    }
    monkeypatch.setitem(harness._READS, f"{GAME}/affordances/{spell['id']}", affordance)
    _open(page, monkeypatch, hands=state["hands"])
    page.tap(f"#my-hand .card[data-card-id='{spell['id']}']")
    page.wait("!!document.querySelector('#popover.card-view:not([hidden])')")
    page.tap("#popover.card-view button.option")
    page.wait("!!document.querySelector('#question-bar .slot-chip')")


def test_a_target_is_chosen_while_the_cast_bar_is_open(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _cast(touch_page, monkeypatch, "bob-c4")
    assert not touch_page.js(PANEL_OPEN)
    card = "#mtg-board .card[data-card-id='bob-c4']"
    touch_page.tap(card)
    touch_page.wait(f'document.querySelector("{card}").classList.contains("chosen")')
    assert not touch_page.js(PANEL_OPEN)


def test_the_folded_cast_bar_uncovers_the_own_lands(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _cast(touch_page, monkeypatch, "alice-l4")
    assert min(_box(touch_page, "#question-fold")[4:]) >= 44
    touch_page.tap("#question-fold")
    assert _box(touch_page, "#question-bar")[3] <= 195
    land = "#mtg-board .card[data-card-id='alice-l4']"
    touch_page.tap(land)
    touch_page.wait(f'document.querySelector("{land}").classList.contains("chosen")')
