"""`ui/touch.js` under Node: who gets the touch screen layout."""

from __future__ import annotations

from ui_node import requires_node, run_module

pytestmark = requires_node

#: A fake window and document; `visit` loads the page once at `search` and
#: answers what the switch did.
_FAKE = """
const stored = new Map();
const storage = {
  getItem: (k) => stored.get(k) ?? null,
  setItem: (k, v) => stored.set(k, v),
  removeItem: (k) => stored.delete(k),
};
const visit = (search, coarse = true, localStorage = storage) => {
  const win = { location: { search }, localStorage, matchMedia: () => ({ matches: coarse }) };
  const link = { media: "not all", dataset: { href: "touch/a.css" } };
  m.applyTouchUi(win, { querySelectorAll: () => [link] });
  return [m.touchUi(win), link.media, link.href ?? null];
};
"""

OFF = [False, "not all", None]
ON = [True, "(pointer: coarse)", "touch/a.css"]


def _run(expression: str) -> list:
    return run_module("touch.js", _FAKE + expression)


def test_it_is_off_until_asked_for() -> None:
    assert _run("[visit(''), m.touchUi()]") == [OFF, False]


def test_the_address_option_is_remembered_and_zero_clears_it() -> None:
    result = _run("[visit('?touch-ui=1'), visit(''), visit('?touch-ui=0'), visit('')]")
    assert result == [ON, ON, OFF, OFF]


def test_a_fine_pointer_never_gets_it() -> None:
    assert _run("visit('?touch-ui=1', false)") == [False, "(pointer: coarse)", "touch/a.css"]


def test_without_storage_the_address_still_counts() -> None:
    result = _run("[visit('?touch-ui=1', true, null), visit('', true, null)]")
    assert result == [ON, OFF]
