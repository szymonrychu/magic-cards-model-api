// The side-panel drawer of mobile mode.
//
// On a phone or a narrow window (`style.css`'s mobile media block) the board
// takes the whole width and `#topbar`, `#banners` and `#side-panel` live in
// `#drawer`, which slides in from the right over the board. `#drawer-toggle`,
// a fixed tab in the reserved right rail, opens and closes it. This module
// only owns the `drawer-open` class on `#game` and the toggle's
// `aria-expanded`; on a desktop the class changes nothing, because there the
// drawer is a `display: contents` wrapper and its panels sit in the grid.
//
// The drawer opens by itself when a new question that needs a choice from
// this seat appears (and closes again once that is answered), except for
// combat declarations and the decision window, answered beside it: `promptKey` names the question, and a key different from
// the last one opens the drawer. The same key on the next poll does not, so a
// player who closed the drawer on a question keeps it closed until a
// different one comes along. With `touchUi()` only the pregame opens it: the
// other questions and a spell being cast have their own bar at the bottom. Plain priority is not such a question: in
// mobile mode Pass and Pass until sit on the rail (`#rail-pass`,
// `render/ribbon.js`'s `renderRailPass`), so holding priority never slides
// the drawer over the board.
//
// With `touchUi()` the button also carries a mark for a buddy proposal that
// arrived while the drawer was closed; opening the drawer clears it, and so
// does the proposal going stale.

import { decisionIsMine } from "./control.js";
import { windowSubject, decisionKey } from "./render/decision_window.js";
import { touchUi } from "./touch.js";
import { currentAdvice, isFresh } from "./advice_model.js";

/**
 * The question needing a choice this seat is being asked right now, as a
 * string that stays the same across polls for as long as the same question
 * stands, or `null` when nothing of the kind waits on this seat. In
 * `#prompt-box`'s own priority order: a finished game asks nothing; the
 * decision window's subject (this seat's mulligan, a scry, a choose-cards);
 * this seat's CR 103.6 opening-hand turn; this seat's pending decision (a
 * popover or `#prompt-box` one, combat declarations included); and a cast or
 * activation being announced in `#casting-strip`. Priority held by this seat
 * is `null`: the rail's Pass controls answer it with the drawer closed.
 */
export function promptKey(app) {
  const state = app && app.state;
  if (!state || !state.you || state.winner || state.drawn) return null;
  const you = state.you;
  const subject = windowSubject(app);
  if (subject) return `window|${subject.key}`;
  if (state.pregame) {
    const pregame = state.pregame;
    return pregame.step !== "mulligan" && pregame.opening_hand_actor === you ? `pregame|${pregame.step}|${you}` : null;
  }
  const pending = state.pending_decision;
  if (pending) return decisionIsMine(state, pending) ? `decision|${decisionKey(pending)}` : null;
  const action = app.action;
  return action ? `action|${action.kind}|${action.cardId}|${action.abilityIndex}` : null;
}

/** A combat declaration is made by clicking creatures and the rail's button,
 * and the decision window floats on its own: the drawer would only cover the
 * cards. */
function answeredOnTheBoard(app, key) {
  if (touchUi()) return !key.startsWith("pregame|");
  const kind = app.state.pending_decision && app.state.pending_decision.kind;
  return key.startsWith("window|") || kind === "declare_attackers" || kind === "declare_blockers";
}

/**
 * Wire `#drawer-toggle` and `#game` under `root` to `store`. Returns
 * `{open(), close(), toggle(), isOpen(), unmount()}`.
 */
export function mountDrawer(root, store) {
  const game = root.querySelector("#game");
  const toggleEl = root.querySelector("#drawer-toggle");
  let open = false;
  let lastKey = null;
  // Whether the drawer is up because a question opened it, not the player.
  let openedByQuestion = false;
  let adviceSeq = null;
  let marked = false;

  const mark = (value) => {
    if (!toggleEl || value === marked) return;
    marked = value;
    toggleEl.classList.toggle("has-news", value);
    if (value) toggleEl.setAttribute("aria-label", "Panel, new buddy proposal");
    else toggleEl.removeAttribute("aria-label");
  };
  const followAdvice = (app) => {
    if (!touchUi() || !app.state || app.replay) return;
    const advice = currentAdvice(app.log, app.state.you);
    // Only a proposal that can still be approved: not an old or resolved one.
    if (!isFresh(advice, app.log)) return mark(false);
    if (advice.seq === adviceSeq) return;
    adviceSeq = advice.seq;
    if (!open) mark(true);
  };

  const set = (value) => {
    open = Boolean(value);
    if (open) mark(false);
    if (game) game.classList.toggle("drawer-open", open);
    if (toggleEl) {
      toggleEl.setAttribute("aria-expanded", open ? "true" : "false");
      toggleEl.setAttribute("title", open ? "Hide the side panel" : "Show the side panel");
    }
  };
  const toggle = () => {
    openedByQuestion = false;
    set(!open);
  };

  const follow = (app) => {
    followAdvice(app);
    const key = promptKey(app);
    if (key === lastKey) return;
    lastKey = key;
    if (key !== null && !answeredOnTheBoard(app, key)) {
      if (!open) {
        openedByQuestion = true;
        set(true);
      }
    } else if (openedByQuestion) {
      openedByQuestion = false;
      set(false);
    }
  };

  if (toggleEl) toggleEl.addEventListener("click", toggle);
  set(false);
  follow(store.get());
  const unsubscribe = store.subscribe(follow);

  return {
    open: () => set(true),
    close: () => set(false),
    toggle,
    isOpen: () => open,
    unmount() {
      if (toggleEl) toggleEl.removeEventListener("click", toggle);
      if (typeof unsubscribe === "function") unsubscribe();
    },
  };
}
