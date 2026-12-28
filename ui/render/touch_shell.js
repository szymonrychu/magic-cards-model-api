// The parts of the page only a touch screen has, mounted once by `main()`:
// the More button, whose list holds what the top line has no room for, the
// low bar at the bottom for a cast and the small questions, and the line that
// says what to tap next while blocking. It also keeps the screen on and makes
// the page installable (`ui/pwa.js`).

import { touchUi } from "../touch.js";
import { promptKey } from "../drawer.js";
import { combatConfirmKind } from "./ribbon.js";
import { mountWakeLock } from "../wake_lock.js";
import { mountPwa } from "../pwa.js";

/** `#more-list`, created on first use: `mountFullscreen()` runs before
 * `mountTouchShell()` and puts its button in first. */
export function moreList(doc) {
  const found = doc.querySelector("#more-list");
  if (found) return found;
  const list = doc.createElement("div");
  list.id = "more-list";
  list.hidden = true;
  doc.querySelector("#game").appendChild(list);
  return list;
}

/** Moves Report, Lobby and Concede into the More list. The elements keep their
 * ids and handlers; `onClose` runs each time the open list closes. */
function mountMoreMenu(doc, onClose) {
  const list = moreList(doc);
  for (const id of ["#report-problem", "#leave-game", "#concede-slot"]) list.appendChild(doc.querySelector(id));
  const toggle = doc.createElement("button");
  toggle.id = "more-toggle";
  toggle.type = "button";
  toggle.textContent = "More";
  toggle.setAttribute("aria-controls", "more-list");
  doc.querySelector("#game").appendChild(toggle);

  const set = (open) => {
    if (!open && !list.hidden) onClose?.();
    list.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  };
  set(false);
  toggle.addEventListener("click", () => set(list.hidden));
  // A tap beside the open list closes it and does nothing else. Capture phase:
  // Concede redraws its button on the first tap, so ask while it is attached.
  doc.addEventListener(
    "click",
    (event) => {
      if (list.hidden || list.contains(event.target) || toggle.contains(event.target)) return;
      event.preventDefault();
      event.stopPropagation();
      set(false);
    },
    true,
  );
  list.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    // Concede's first tap only arms it (`danger`, not yet `armed`): stay open.
    if (button && (!button.classList.contains("danger") || button.classList.contains("armed"))) set(false);
  });
}

/** The Panel is closed during a cast or a small question, so both move out of
 * it. The elements keep their ids and renderers. A button folds the bar away
 * from the hand and lands, until the next question or cast. */
function mountQuestionBar(doc, store) {
  const bar = doc.createElement("div");
  bar.id = "question-bar";
  for (const id of ["#casting-strip", "#decision-popover"]) bar.appendChild(doc.querySelector(id));
  const fold = doc.createElement("button");
  fold.id = "question-fold";
  fold.type = "button";
  const set = (folded) => {
    bar.classList.toggle("folded", folded);
    fold.textContent = folded ? "Show question" : "Hide";
    fold.setAttribute("aria-expanded", String(!folded));
  };
  set(false);
  fold.addEventListener("click", () => set(!bar.classList.contains("folded")));
  bar.appendChild(fold);
  doc.querySelector("#game").appendChild(bar);
  let asked = promptKey(store.get());
  store.subscribe((app) => {
    const key = promptKey(app);
    if (key !== asked) set(false);
    asked = key;
  });
}

function mountCombatLine(doc, store) {
  const line = doc.createElement("div");
  line.id = "combat-line";
  line.hidden = true;
  doc.querySelector("#game").appendChild(line);
  store.subscribe((app) => {
    line.hidden = !app.state || Boolean(app.replay) || combatConfirmKind(app) !== "declare_blockers";
    if (line.hidden) return;
    const blocker = (app.state.battlefield || []).find((c) => c.id === app.pendingBlocker);
    if (blocker) line.textContent = `Now tap the attacker that ${blocker.name} blocks.`;
    else if (Object.keys(app.combatDraft || {}).length) line.textContent = "Tap another of your creatures, or Block.";
    else line.textContent = "Tap your creature, then the attacker it blocks.";
  });
}

export function mountTouchShell(doc, { store, onClose } = {}) {
  if (!touchUi()) return;
  mountMoreMenu(doc, onClose);
  mountQuestionBar(doc, store);
  mountCombatLine(doc, store);
  mountWakeLock(doc, store);
  mountPwa(doc);
}
