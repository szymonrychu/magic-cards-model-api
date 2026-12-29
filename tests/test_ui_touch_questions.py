"""Questions on a touch screen: the low bar for a small question and a cast,
and the decision window that fills a phone.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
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
  globalThis.window = { matchMedia: () => ({ matches: true }) };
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
    page.open(GAME_PATH)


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


_MODES = {
    "instruction": "Choose two",
    "minimum": 2,
    "maximum": 2,
    "options": [
        {"number": 1, "text": "Target player creates X 0/1 Eldrazi Spawn creature tokens."},
        {"number": 2, "text": "Target player scries X, then draws a card."},
        {"number": 3, "text": "Exile target creature with mana value X or less."},
        {"number": 4, "text": "Exile up to X target cards from graveyards."},
    ],
}
_IN_SIGHT = """[...document.querySelectorAll(
    '.strip-head, .strip-actions, .casting-strip .chip, .x-step')]
  .filter((e) => e.getClientRects().length)
  .every((e) => { const r = e.getBoundingClientRect(), x = r.x + r.width / 2;
    return [r.y + 4, r.bottom - 4].every((y) => e.contains(document.elementFromPoint(x, y))); })"""


def _forward(page: TouchPage, text: str) -> None:
    """Taps the bar's one button that goes on, once it says `text` and can be used."""
    button = "#casting-strip .strip-actions .primary:not(:disabled)"
    page.wait(f"document.querySelector('{button}')?.textContent === '{text}'")
    page.tap(button)


@pytest.mark.parametrize("size", [(390, 664), (844, 340)])
def test_a_command_with_x_and_two_targets_is_cast_without_scrolling(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    size: tuple[int, int],
) -> None:
    state = _crowded_state()
    spell = state["hands"]["alice"][0]
    spell["cast"] = {"targeting": {"targets_anything": True}, "needs_x": True, "modes": _MODES}
    affordance = {
        "targets_anything": True,
        "understood": True,
        "requirements": [
            {"phrase": "target player", "count": 1, "minimum": 1, "mode": 2},
            {"phrase": "target creature", "count": 1, "minimum": 1, "mode": 3},
        ],
        "candidates": [
            {"kind": "player", "id": "alice", "requirements": [0]},
            {"kind": "card", "id": "bob-c4", "requirements": [1]},
        ],
    }
    monkeypatch.setitem(harness._READS, f"{GAME}/affordances/{spell['id']}", affordance)
    _open(touch_page, monkeypatch, size, hands=state["hands"])
    touch_page.tap(f"#my-hand .card[data-card-id='{spell['id']}']")
    touch_page.wait("!!document.querySelector('#popover.card-view:not([hidden])')")
    touch_page.tap("#popover.card-view button.option")
    touch_page.wait("!!document.querySelector('#casting-strip .chip')")
    assert touch_page.js(_IN_SIGHT)
    chips = (
        "[...document.querySelectorAll('#casting-strip .chip')]"
        ".map((e) => e.getBoundingClientRect().toJSON())"
    )
    unchosen = touch_page.js(chips)

    for choice in (".chip:nth-child(2)", ".chip:nth-child(3)", ".x-step input + button"):
        touch_page.tap(f"#casting-strip {choice}")
        touch_page.wait("!document.body.classList.contains('busy')")
    touch_page.tap("#casting-strip .x-step input + button")
    touch_page.wait("document.querySelector('[data-field=x]').value === '2'")
    assert touch_page.js(_IN_SIGHT)
    # choosing moved no chip: a second tap may be aimed before the repaint
    assert touch_page.js(chips) == unchosen
    _forward(touch_page, "Targets")
    touch_page.wait("document.querySelectorAll('.slot-chip').length === 2")

    you, creature = ".player-badge:not(.opp)", "#mtg-board .card[data-card-id='bob-c4']"
    touch_page.tap(you)
    touch_page.wait(f"document.querySelector('{you}').classList.contains('chosen')")
    touch_page.tap(creature)
    touch_page.wait(f'document.querySelector("{creature}").classList.contains("chosen")')
    assert touch_page.js(_IN_SIGHT)
    assert _box(touch_page, "#question-bar")[1] >= _box(touch_page, you)[3] - 2

    casts = f"{GAME}/actions/cast"
    assert all(body.get("dry_run") for path, body in touch_page.posts if path == casts)
    touch_page.posts.clear()
    _forward(touch_page, "Cast")
    assert _answers(touch_page) == [casts]
    body = touch_page.posts[0][1]
    assert (body["modes"], body["x_value"]) == ([2, 3], 2)
    assert body["targets"] == ["alice", "bob-c4"]


def _serve_posts(monkeypatch: pytest.MonkeyPatch, answer: Callable[[str, Any], Any]) -> None:
    """Answers each POST with what `answer(path, body)` returns."""

    def do_POST(handler: Any) -> None:  # noqa: N802 - the http.server hook name
        body = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])) or "null")
        path = handler.path.split("?")[0]
        handler.posts.append((handler.path, body))
        reply = json.dumps(answer(path, body)).encode()
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(reply)))
        handler.end_headers()
        handler.wfile.write(reply)

    monkeypatch.setattr(harness._Handler, "do_POST", do_POST)


def _announce(page: TouchPage, monkeypatch: pytest.MonkeyPatch, targets: bool = False) -> None:
    """A spell with an X, announced from the hand, on a page that records its errors."""
    state = _crowded_state()
    spell = state["hands"]["alice"][0]
    spell["cast"] = {"targeting": {"targets_anything": targets}, "needs_x": True}
    affordance = {
        "targets_anything": targets,
        "understood": True,
        "requirements": [{"phrase": "target creature", "count": 1, "minimum": 1}]
        if targets
        else [],
        "candidates": [{"kind": "card", "id": "bob-c4", "requirements": [0]}] if targets else [],
    }
    monkeypatch.setitem(harness._READS, f"{GAME}/affordances/{spell['id']}", affordance)
    _open(page, monkeypatch, hands=state["hands"])
    page.js("window.__errors = []; addEventListener('error', (e) => __errors.push(e.message))")
    page.tap(f"#my-hand .card[data-card-id='{spell['id']}']")
    page.wait("!!document.querySelector('#popover.card-view:not([hidden])')")
    page.tap("#popover.card-view button.option")
    page.wait("!!document.querySelector('[data-field=x]')")


_GO = "#casting-strip .strip-actions .primary"
_RAISE = "#casting-strip [aria-label='Raise X']"
_LOWER = "#casting-strip [aria-label='Lower X']"
_X = "document.querySelector('[data-field=x]').value"
_STRIP_ERROR = "document.querySelector('#casting-strip > .error')"


_KEEP = "#casting-strip input[type=checkbox]"


@pytest.mark.parametrize(("refusal", "second"), [(None, _GO), ("not now", _GO), (None, _KEEP)])
def test_a_second_tap_survives_the_answer(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    refusal: str | None,
    second: str,
) -> None:
    answered = threading.Event()

    def answer(path: str, body: Any) -> Any:
        if body.get("dry_run"):
            return {"allowed": True}
        answered.wait(10)
        return {"allowed": False, "reason": refusal} if refusal else {"allowed": True}

    _serve_posts(monkeypatch, answer)
    _announce(touch_page, monkeypatch)
    touch_page.tap(_RAISE)
    touch_page.wait(f"!!document.querySelector('{_GO}:not(:disabled)')")
    touch_page.tap(_GO)
    x, y = _box(touch_page, second)[:2]
    point = [{"x": x + 5, "y": y + 5}]
    touch_page.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=point)
    answered.set()
    time.sleep(0.5)  # the answer arrives under the finger
    touch_page.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    if refusal:
        touch_page.wait(f"{_STRIP_ERROR}?.textContent.includes('{refusal}')")
    else:
        touch_page.wait("document.querySelector('#casting-strip').hidden")
    assert touch_page.js("window.__errors") == []


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_late_refusal_leaves_a_changed_x_alone(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    dry_run: bool,
) -> None:
    answered, sent = threading.Event(), threading.Event()

    def answer(path: str, body: Any) -> Any:
        if body["x_value"] == 2 and bool(body.get("dry_run")) is dry_run:
            sent.set()
            answered.wait(10)
            return {"allowed": False, "reason": "too late"}
        return {"allowed": True}

    _serve_posts(monkeypatch, answer)
    _announce(touch_page, monkeypatch)
    for x in ("1", "2"):
        touch_page.tap(_RAISE)
        touch_page.wait(f"{_X} === '{x}'")
    if not dry_run:
        touch_page.wait(f"!!document.querySelector('{_GO}:not(:disabled)')")
        touch_page.tap(_GO)
    assert sent.wait(10)
    touch_page.tap(_LOWER)
    touch_page.wait(f"{_X} === '1'")
    answered.set()
    time.sleep(0.5)
    assert touch_page.js(f"[{_X}, !!{_STRIP_ERROR}]") == ["1", False]


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_refusal_is_shown_after_keep_priority_is_ticked(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    dry_run: bool,
) -> None:
    answered, sent = threading.Event(), threading.Event()

    def answer(path: str, body: Any) -> Any:
        if bool(body.get("dry_run")) is dry_run:
            sent.set()
            answered.wait(10)
            return {"allowed": False, "reason": "not now"}
        return {"allowed": True}

    _serve_posts(monkeypatch, answer)
    _announce(touch_page, monkeypatch)
    touch_page.tap(_RAISE)
    if not dry_run:
        touch_page.wait(f"!!document.querySelector('{_GO}:not(:disabled)')")
        touch_page.tap(_GO)
    assert sent.wait(10)
    keep = _KEEP
    ticked = touch_page.js(f"document.querySelector('{keep}').checked")
    touch_page.tap(keep)
    touch_page.wait(f"document.querySelector('{keep}').checked !== {json.dumps(ticked)}")
    answered.set()
    touch_page.wait(f"{_STRIP_ERROR}?.textContent.includes('not now')")
    assert touch_page.js(f"document.querySelector('{keep}').checked") is not ticked


def test_a_typed_x_out_of_range_is_seen_before_it_is_cast(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_posts(monkeypatch, lambda path, body: {"allowed": True})
    _announce(touch_page, monkeypatch)
    touch_page.js(
        "import('./app.js').then(({ store }) => { const { cardId } = store.get().action;"
        " store.set({ actionRows: { cardId, rows:"
        " [{ kind: 'cast', card_id: cardId, x_range: [0, 5] }] } }); })"
    )
    touch_page.wait("document.querySelector('[data-field=x]').max === '5'")
    touch_page.tap("#casting-strip [data-field=x]")
    touch_page.command("Input.insertText", text="9")
    touch_page.tap(_GO)
    touch_page.wait(f"{_X} === '5' && !!document.querySelector('{_GO}:not(:disabled)')")
    assert all(body.get("dry_run") for _, body in touch_page.posts)
    touch_page.tap(_GO)
    touch_page.wait("document.querySelector('#casting-strip').hidden")
    assert [b["x_value"] for _, b in touch_page.posts if not b.get("dry_run")] == [5]


def test_a_typed_x_takes_one_tap_on_targets(
    touch_page: TouchPage,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _serve_posts(monkeypatch, lambda path, body: {"allowed": True})
    _announce(touch_page, monkeypatch, targets=True)
    touch_page.tap("#casting-strip [data-field=x]")
    touch_page.command("Input.insertText", text="3")
    touch_page.tap(_GO)
    touch_page.wait("!!document.querySelector('#casting-strip.picking .slot-chip')")
