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
  seq, action: "advice",
  detail: { player: "alice", method: "POST", path: "/x", based_on_seq: seq - 1 },
});
(async () => {
  (await import(TOUCH_URL)).applyTouchUi(window, { querySelectorAll: () => [] });
  const S = await import(STORE_URL);
  const state = { you: "alice", players: [], pending_decision: null };
  // the first read of the log: a proposal the game has already moved past
  const old = [advice(1), { seq: 2, action: "pass_priority", detail: {} }];
  const store = S.createStore({ state, action: null, log: { entries: old } });
  const drawer = m.mountDrawer(document, store);
  const seen = [];
  const note = () => seen.push(TOGGLE.classList.contains("has-news"));
  const read = (...entries) => { store.set({ log: { entries } }); note(); };
  note();
  read(advice(3));
  drawer.open(); note();
  read(advice(4));
  drawer.close(); read(advice(4));
  read(advice(5));
  read(advice(5), { seq: 6, action: "pass_priority", detail: {} });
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
    assert _marks("?touch-ui=1") == [False, True, False, False, False, True, False]


@requires_node
def test_without_the_touch_layout_there_is_no_mark() -> None:
    assert _marks("") == [False] * 7


@requires_node
def test_the_screen_stays_on_only_during_a_visible_running_game() -> None:
    result = run_module(
        "wake_lock.js",
        """
        let held = 0, asked = 0, refuse = false, listener;
        const on = {};
        const nav = { wakeLock: { request: async () => {
          asked++;
          if (refuse) throw new Error("no");
          held++;
          return { release: async () => { held--; } };
        } } };
        const doc = {
          visibilityState: "visible",
          addEventListener: (type, fn) => { on[type] = fn; },
        };
        let app = { gameId: null, state: null, replay: null };
        const store = { get: () => app, subscribe: (fn) => { listener = fn; } };
        const settle = () => new Promise((done) => setTimeout(done, 0));
        const seen = [];
        const step = async (patch, visibility) => {
          app = { ...app, ...patch };
          if (!visibility) listener(app);
          else { doc.visibilityState = visibility; on.visibilitychange(); }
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
          await step({});                                        // no retry per poll
          refuse = false;
          const tap = async () => { on.click(); await settle(); seen.push([held, asked]); };
          await tap();                                           // a tap acquires
          await tap();                                           // already held
          m.mountWakeLock(doc, store, {});                       // no such API
          return seen;
        })()
        """,
    )
    opened = [[0, 0], [1, 1], [1, 1], [0, 1], [1, 2], [0, 2], [1, 3], [0, 3]]
    refused_then_tapped = [[0, 4], [0, 4], [1, 5], [1, 5]]
    assert result == opened + refused_then_tapped


_REDRAWS = """
globalThis.window = {
  location: { search: SEARCH },
  matchMedia: () => ({ matches: true }),
};
const PANEL = box("side-panel");
const BOX = box("stops-box");
PANEL.appendChild(BOX);
for (const id of ["prompt-box", "casting-strip", "priority-box", "rail-pass"]) box(id);
// as a browser may do when the focused button goes: the Panel jumps to its top
const remove = BOX.removeChild.bind(BOX);
BOX.removeChild = (node) => { PANEL.scrollTop = 0; return remove(node); };
(async () => {
  (await import(TOUCH_URL)).applyTouchUi(window, { querySelectorAll: () => [] });
  const S = await import(STORE_URL);
  const stops = { mine: [], theirs: [] };
  const state = { you: "alice", players: [], pending_decision: null, step: "draw" };
  const store = S.createStore({ state, stops, action: null, log: { entries: [] } });
  m.mountRibbon(document, store, {});
  store.set({ polling: true });
  PANEL.scrollTop = 120;
  const seen = [];
  const redraw = (patch) => {
    const before = BOX.firstChild;
    store.set(patch);
    seen.push([BOX.firstChild !== before, PANEL.scrollTop]);
  };
  redraw({ polling: false });                             // a poll
  redraw({ stops: { mine: ["upkeep"], theirs: [] } });    // a tap
  return seen;
})()
"""


def _redraws(search: str) -> list:
    return run_module(
        "render/ribbon.js",
        FAKE_DOM + _REDRAWS,
        SEARCH=search,
        STORE_URL=(UI / "store.js").as_uri(),
        TOUCH_URL=(UI / "touch.js").as_uri(),
    )


@requires_node
def test_the_stops_stay_under_the_finger() -> None:
    assert _redraws("?touch-ui=1") == [[False, 120], [True, 120]]


@requires_node
def test_without_the_touch_layout_every_poll_redraws_the_stops() -> None:
    assert _redraws("") == [[True, 0], [True, 0]]


# What a red run needs to tell a scrolled, closed or covered Panel apart.
_WHERE = """(() => {
  const icon = document.querySelector(ICON);
  const box = (e) => {
    const r = e.getBoundingClientRect();
    return [r.x, r.y, r.width, r.height].map(Math.round);
  };
  const name = (e) => `${e.tagName}#${e.id}.${e.getAttribute("class") || ""}`;
  const r = icon?.getBoundingClientRect();
  const panel = document.querySelector("#side-panel");
  const drawer = document.querySelector("#drawer");
  return JSON.stringify({
    taps: window.__taps,
    icon: icon && box(icon),
    state: icon?.dataset.state,
    at_its_centre: r && document.elementsFromPoint(r.x + r.width / 2, r.y + r.height / 2)
      .slice(0, 4).map(name),
    panel: box(panel),
    panel_scroll: [panel.scrollTop, panel.scrollHeight, panel.clientHeight],
    panel_parts: [...panel.children].map((e) => [e.id, ...box(e)]),
    drawer: box(drawer),
    drawer_scroll: drawer.scrollTop,
    drawer_open: document.querySelector("#game").classList.contains("drawer-open"),
    drawer_moving: drawer.getAnimations().length,
    focus: document.activeElement && name(document.activeElement),
    page: [scrollX, scrollY, innerWidth, innerHeight, visualViewport.scale],
  });
})()"""


def test_a_tapped_step_icon_goes_through_four_states(touch_page: TouchPage) -> None:  # noqa: F811
    touch_page.screen(844, 390)
    touch_page.open(f"{GAME_PATH}?touch-ui=1")
    icon = '.stop-icon[data-step="upkeep"]'
    query = f"document.querySelector({json.dumps(icon)})"
    touch_page.wait(f"!!{query}")
    touch_page.tap("#drawer-toggle")
    # scrolled into view and the Panel done sliding in: the icon is on top
    touch_page.wait(
        "document.querySelector('#drawer').getAnimations().length === 0 &&"
        f" (() => {{ const e = {query}; e.scrollIntoView({{block: 'center'}});"
        " const r = e.getBoundingClientRect();"
        " return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })()"
    )
    assert touch_page.js(f"{query}.offsetWidth >= 44 && {query}.offsetHeight >= 44")
    assert touch_page.js(f"{query}.dataset.state") == "off"
    # what reached the page, to tell a lost tap from a misplaced one
    touch_page.js(
        "window.__taps = []; for (const type of ['pointerdown', 'pointercancel', 'click'])"
        " addEventListener(type, (e) => __taps.push(`${type} ${e.target.className}`), true)"
    )
    on_top = (
        f"(() => {{ const e = {query}; const r = e.getBoundingClientRect();"
        " return e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); })()"
    )
    for state in ["mine", "theirs", "both", "off"]:
        try:
            # a redraw replaces the icon: it has to be under the finger again
            touch_page.wait(on_top)
            touch_page.tap(icon)
            touch_page.wait(f"{query}.dataset.state === '{state}'")
        except AssertionError as error:
            where = touch_page.js(_WHERE.replace("ICON", json.dumps(icon)))
            raise AssertionError(f"{error}; the page: {where}") from None
