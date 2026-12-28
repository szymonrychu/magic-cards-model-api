"""The Panel on a touch screen: one icon per step that cycles through whose turn
it stops on, a mark on the Panel button for a new buddy proposal, and a screen
that stays on during a running game.
"""

from __future__ import annotations

import json

from test_ui_preview import FAKE_DOM
from touch_page import GAME_PATH, TouchPage, touch_page  # noqa: F401 - a fixture
from ui_node import UI, requires_node, run_module


@requires_node
def test_a_step_cycles_off_mine_theirs_both() -> None:
    result = run_module(
        "priority.js",
        """
        let stops = { mine: [], theirs: [] };
        const seen = [];
        for (let i = 0; i < 4; i++) {
          const next = m.nextStopSide(stops, "draw");
          seen.push(next);
          stops = {
            mine: ["mine", "both"].includes(next) ? ["draw"] : [],
            theirs: ["theirs", "both"].includes(next) ? ["draw"] : [],
          };
          seen.push(m.stopSide(stops, "draw"));
        }
        seen
        """,
    )
    assert result == ["mine", "mine", "theirs", "theirs", "both", "both", "off", "off"]


_MARK = """
globalThis.window = {
  location: { search: SEARCH },
  matchMedia: () => ({ matches: true }),
};
const GAME_EL = box("game");
const TOGGLE = document.createElement("button");
TOGGLE.setAttribute("id", "drawer-toggle");
GAME_EL.appendChild(TOGGLE);
const advice = (seq) => ({
  seq, action: "advice", detail: { player: "alice", method: "POST", path: "/x" },
});
(async () => {
  (await import(TOUCH_URL)).applyTouchUi(window, { querySelectorAll: () => [] });
  const S = await import(STORE_URL);
  const state = { you: "alice", players: [], pending_decision: null };
  const store = S.createStore({ state, action: null, log: { entries: [] } });
  const drawer = m.mountDrawer(document, store);
  const seen = [];
  const note = () => seen.push(TOGGLE.classList.contains("has-news"));
  const arrive = (seq) => { store.set({ log: { entries: [advice(seq)] } }); note(); };
  note();
  arrive(1);
  drawer.open(); note();
  arrive(2);
  drawer.close(); arrive(2);
  arrive(3);
  return seen;
})()
"""


def _marks(search: str) -> list[bool]:
    return run_module(
        "drawer.js",
        FAKE_DOM + _MARK,
        SEARCH=search,
        STORE_URL=(UI / "store.js").as_uri(),
        TOUCH_URL=(UI / "touch.js").as_uri(),
    )


@requires_node
def test_the_panel_button_is_marked_for_a_new_proposal() -> None:
    assert _marks("?touch-ui=1") == [False, True, False, False, False, True]


@requires_node
def test_without_the_touch_layout_there_is_no_mark() -> None:
    assert _marks("") == [False] * 6


@requires_node
def test_the_screen_stays_on_only_during_a_visible_running_game() -> None:
    result = run_module(
        "wake_lock.js",
        """
        let held = 0, asked = 0, refuse = false, onVisibility, listener;
        const nav = { wakeLock: { request: async () => {
          asked++;
          if (refuse) throw new Error("no");
          held++;
          return { release: async () => { held--; } };
        } } };
        const doc = {
          visibilityState: "visible",
          addEventListener: (type, fn) => { onVisibility = fn; },
        };
        let app = { gameId: null, state: null, replay: null };
        const store = { get: () => app, subscribe: (fn) => { listener = fn; } };
        const settle = () => new Promise((done) => setTimeout(done, 0));
        const seen = [];
        const step = async (patch, visibility) => {
          app = { ...app, ...patch };
          if (visibility) { doc.visibilityState = visibility; onVisibility(); } else listener(app);
          await settle();
          seen.push([held, asked]);
        };
        (async () => {
          m.mountWakeLock(doc, store, nav);
          await step({});                                        // lobby
          await step({ gameId: "g", state: {} });                // running game
          await step({ state: {} });                             // next poll
          await step({}, "hidden");
          await step({}, "visible");
          await step({ replay: {} });
          await step({ replay: null });
          await step({ state: { winner: "alice" } });            // game over
          refuse = true;
          await step({ state: {} });                             // refused, silently
          m.mountWakeLock(doc, store, {});                       // no such API
          return seen;
        })()
        """,
    )
    assert result == [[0, 0], [1, 1], [1, 1], [0, 1], [1, 2], [0, 2], [1, 3], [0, 3], [0, 4]]


def test_a_tapped_step_icon_goes_through_four_states(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(844, 390)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    icon = '.stop-icon[data-step="upkeep"]'
    query = f"document.querySelector({json.dumps(icon)})"
    touch_page.wait(f"!!{query}")
    touch_page.tap("#drawer-toggle")
    # scrolled into view and the Panel done sliding in: the icon is on top
    touch_page.wait(
        f"(() => {{ const e = {query}; e.scrollIntoView({{block: 'center'}});"
        " const r = e.getBoundingClientRect();"
        " return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })()"
    )
    assert touch_page.js(f"{query}.offsetWidth >= 44 && {query}.offsetHeight >= 44")
    assert touch_page.js(f"{query}.dataset.state") == "off"
    for state in ["mine", "theirs", "both", "off"]:
        touch_page.tap(icon)
        touch_page.wait(f"{query}.dataset.state === '{state}'")
