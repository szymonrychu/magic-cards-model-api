// The lobby: pick two decks (bundled, uploaded, or pasted), validate them,
// and start a game. Ported from the old `ui/app.js`'s lobby functions -
// `loadBundledDecks`, `wireDeckPicker`, `validateAndReport`, `renderValidation`,
// `startGame` (roughly app.js:256-385) - onto the new `api.js` helper and a
// mountable-module shape, rather than the old file's `$`/globals.
//
// `mountLobby(root, store, handlers)` wires the two deck pickers (`#you-*` /
// `#ai-*`), the seed field, and `#start-game`. On a successful
// `POST /api/lobby/games` it calls `handlers.startGame({game_id, uid, aiUid})` -
// `ui/app.js` (Task 17) owns everything after that: hiding `#lobby`, showing
// `#game`, and the first poll.
//
// This module also fires the AI seat's own
// `POST /api/lobby/games/{id}/ai-seat/start`, the way the old code did right
// after creating the game - but, unlike the old code, does not render its
// result. `showFallbackBox`/`showAiError` read `renderAiPanel`'s state, and
// that panel only exists once the game screen is up; Task 17's own brief
// lists both as pieces it ports into `app.js`. By the time this POST
// resolves, `handlers.startGame` has already handed off to the game screen,
// whose own poll loop fetches AI-seat status independently - so nothing here
// needs to await it or show anything for it beyond a console line if it
// fails outright.
//
// Task 9 adds the lobby's own game list: `#games-tbody` gets one row per
// game this browser has ever started or opened (`mcm.games.v1`, via
// `lobby_model.js`'s storage helpers), joined against
// `GET /api/lobby/games?uids=...` through `lobbyViewModel`. Open re-enters a
// game the same way a fresh Start does (`handlers.startGame`); End calls
// `DELETE /api/lobby/games/{id}?uid=` and drops the row from storage.
//
// Two rows against the same opponent on the same decks used to render
// identically - opponent, turn, model/effort and nothing else - which is
// what let a person click the wrong one. Every row now also carries a
// short, stable game id (`shortGameId`) and a relative "when"
// (`relativeTime`/`rowTimestamp`), and `list_lobby_games` lists newest
// first rather than oldest first, so the game just played reads at the top
// with something to actually tell it apart from an older one. The state
// cell is a pill rather than plain text, so the one row that can actually
// be acted on right now (`playing`) is visually distinct from a finished,
// ended, or unopenable one.

import { api } from "../api.js";
import {
  seatEntry,
  buddyControlState,
  lobbyViewModel,
  loadSavedGames,
  saveGames,
  dropSavedGame,
  upsertSavedGame,
  shortGameId,
  relativeTime,
  rowTimestamp,
  waitPopupModel,
} from "../lobby_model.js";
import { apiBase, lobbyBase } from "../config.js";
import { touchUi } from "../touch.js";

function $(root, sel) {
  return root.querySelector(sel);
}

function escapeHtml(s) {
  return String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );
}

/** What each picker starts on: the last bundled deck picked in this browser,
 * else these two, so a game is one click away. */
const DEFAULT_DECKS = { "#you-bundled": "boros_energy.txt", "#ai-bundled": "dimir_control.txt" };
const DECKS_KEY = "mcm.decks.v1";

function rememberedDecks() {
  try {
    return JSON.parse(currentStorage().getItem(DECKS_KEY)) || {};
  } catch {
    return {};
  }
}

async function loadBundledDecks(root) {
  const { decks } = await api("GET", `${apiBase()}/decks`);
  for (const selId of ["#you-bundled", "#ai-bundled"]) {
    const sel = $(root, selId);
    if (!sel) continue;
    for (const name of decks) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      sel.appendChild(opt);
    }
    const picked = rememberedDecks()[selId] || DEFAULT_DECKS[selId];
    // a deck that has left the bundle falls back to the first one there
    const wanted = decks.includes(picked) ? picked : decks[0];
    const text = $(root, selId.replace("bundled", "text"));
    if (wanted && text && !text.value) {
      sel.value = wanted;
      await loadDeckText(sel, text, wanted);
    }
  }
}

/** Writes the deck only while `select` still asks for it: a late answer must not
 * overwrite what was picked, typed or pasted since. */
async function loadDeckText(select, textarea, name) {
  const { text } = await api("GET", `${apiBase()}/decks/${encodeURIComponent(name)}`);
  if (select.value === name) textarea.value = text;
}

/** Whether AI seats run as Sessions, as `seat-pairs` says: what a finished
 * game still waits for differs between that and Jobs. */
let sessionMode = false;

/** Shows the server's first pair, the one it plays by default, in
 * `#<seat>-agent` of every AI seat. No pairs or no session mode, no drop-down. */
async function loadSeatPairs(root) {
  const selects = Object.keys(SEAT_IS_AI)
    .filter((seat) => SEAT_IS_AI[seat])
    .map((seat) => $(root, `#${seat}-agent`))
    .filter(Boolean);
  if (!selects.length) return;
  const { pairs, sessions } = await api("GET", `${lobbyBase()}/seat-pairs`);
  sessionMode = Boolean(sessions);
  if (!sessions || !pairs.length) return;
  for (const sel of selects) {
    const { model, effort } = pairs[0];
    const opt = document.createElement("option");
    opt.value = `${model}/${effort}`;
    opt.textContent = `${model} ${effort}`;
    sel.appendChild(opt);
    sel.value = opt.value;
    if (sel.parentNode) sel.parentNode.hidden = false;
  }
}

function wireDeckPicker(root, prefix) {
  const bundled = $(root, `#${prefix}-bundled`);
  if (bundled) {
    bundled.addEventListener("change", async (e) => {
      if (!e.target.value) return;
      try {
        const picked = { ...rememberedDecks(), [`#${prefix}-bundled`]: e.target.value };
        currentStorage().setItem(DECKS_KEY, JSON.stringify(picked));
      } catch {
        // no storage: the defaults next time
      }
      await loadDeckText(bundled, $(root, `#${prefix}-text`), e.target.value);
    });
  }
  const upload = $(root, `#${prefix}-upload`);
  if (upload) {
    upload.addEventListener("change", (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const field = $(root, `#${prefix}-text`);
        field.value = reader.result;
        field.dispatchEvent?.(new Event("input"));
      };
      reader.readAsText(file);
    });
  }
  const validateBtn = $(root, `#${prefix}-validate`);
  if (validateBtn) validateBtn.addEventListener("click", () => validateAndReport(root, prefix));
}

const OWN_DECK_KEY = "mcm.ownDeck.v1";

/** Your own uploaded, typed or pasted decklist, kept on this device only;
 * empty text forgets it (a bundled pick is kept under `DECKS_KEY`). */
function rememberOwnDeck(text) {
  try {
    if (text.trim()) currentStorage().setItem(OWN_DECK_KEY, text);
    else currentStorage().removeItem(OWN_DECK_KEY);
  } catch {
    // no storage: nothing to come back to
  }
}

function rememberedOwnDeck() {
  try {
    return currentStorage().getItem(OWN_DECK_KEY) || "";
  } catch {
    return "";
  }
}

async function pasteDeck(field, status) {
  let text = null;
  try {
    text = await navigator.clipboard.readText();
  } catch {
    // refused, or no clipboard on this origin
  }
  if (text && text.trim()) {
    field.value = text;
    field.dispatchEvent(new Event("input"));
    status.textContent = "Pasted.";
    return;
  }
  status.textContent =
    text === null ? "Could not read the clipboard. Paste into the field." : "The clipboard is empty.";
  field.closest("details").open = true;
  field.focus();
}

/** Touch screens: each deck's list stays in view, with a Paste button; name,
 * upload, text and check fold away. */
function mountTouchDeck(root, prefix) {
  const bundled = $(root, `#${prefix}-bundled`);
  const field = $(root, `#${prefix}-text`);
  const paste = document.createElement("button");
  paste.type = "button";
  paste.id = `${prefix}-paste`;
  paste.textContent = "Paste decklist";
  const status = document.createElement("div");
  status.className = "hint paste-status";
  status.setAttribute("aria-live", "polite");
  paste.addEventListener("click", () => pasteDeck(field, status));

  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "Name and decklist";
  details.appendChild(summary);
  bundled.parentNode.after(paste, status, details);
  for (const id of ["name", "upload", "text"]) details.appendChild($(root, `#${prefix}-${id}`).parentNode);
  details.appendChild($(root, `#${prefix}-validate`));
  details.appendChild($(root, `#${prefix}-validation`));

  field.addEventListener("input", () => {
    bundled.value = "";
    if (prefix === "you") rememberOwnDeck(field.value);
  });
  if (prefix !== "you") return;
  bundled.addEventListener("change", () => {
    if (bundled.value) rememberOwnDeck("");
  });
  // Before the bundled list arrives: it leaves a filled field alone.
  const kept = rememberedOwnDeck();
  if (kept) {
    field.value = kept;
    bundled.value = "";
  }
}

/** Touch screens: Start stays at the bottom of the screen with the error text
 * above it; the seed scrolls with the form. */
function mountTouchFooter(root) {
  const footer = $(root, "#start-game").parentNode;
  footer.before($(root, "#seed").parentNode);
  footer.prepend($(root, "#start-error"));
}

async function validateAndReport(root, prefix) {
  const text = $(root, `#${prefix}-text`).value;
  const out = $(root, `#${prefix}-validation`);
  out.innerHTML = "checking...";
  if (!text.trim()) {
    out.innerHTML = '<span class="card-error">paste or pick a decklist first</span>';
    return null;
  }
  try {
    const result = await api("POST", `${apiBase()}/decks/validate`, { text });
    renderValidation(out, result);
    return result;
  } catch (err) {
    out.innerHTML = `<span class="card-error">${escapeHtml(err.message)}</span>`;
    return null;
  }
}

/** `unaudited` renders as "likely not working" everywhere a person reads it,
 * rather than the engine's own internal tier name: nobody has checked the
 * clause either way, so it is treated the same as any other not-fully-
 * supported card rather than given a softer read. `silent` and `notice`
 * keep their own words - both are already a definite verdict. */
function supportTierLabel(status) {
  return status === "unaudited" ? "likely not working" : status;
}

/** Flow 6 (W2): "May not be fully supported" - the panel that goes under a
 * submitted/loaded decklist, listing each card `support_warnings` flagged
 * with its own unsupported clause excerpt(s), sourced entirely from
 * `warnings` (never hard-coded here). Empty state shows nothing: `warnings`
 * empty or absent renders the empty string, not an empty panel. */
function renderSupportWarnings(warnings) {
  if (!warnings || !warnings.length) return "";
  const items = warnings
    .map((w) => {
      const tier = supportTierLabel(w.status);
      const excerpts = (w.clauses || [])
        .map((c) => escapeHtml(c.text))
        .join("; ");
      const excerptHtml = excerpts ? `: ${excerpts}` : "";
      return (
        `<li><span class="support-tier support-${escapeHtml(w.status)}">${escapeHtml(tier)}</span> ` +
        `<strong>${escapeHtml(w.card)}</strong>${excerptHtml}</li>`
      );
    })
    .join("");
  return (
    '<div class="support-warnings">' +
    "<h4>May not be fully supported</h4>" +
    `<ul>${items}</ul>` +
    "</div>"
  );
}

export function renderValidation(out, result) {
  const lines = [];
  if (result.valid) {
    lines.push(
      `<div class="ok">legal: ${result.mainboard_size} mainboard, ${result.sideboard_size} sideboard</div>`
    );
  } else {
    for (const e of result.errors) {
      lines.push(
        `<div class="card-error">${escapeHtml(e.card ? `${e.card}: ` : "")}${escapeHtml(e.message)}</div>`
      );
    }
  }
  for (const w of result.warnings || []) {
    lines.push(`<div class="card-warning">${escapeHtml(w.message)}</div>`);
  }
  out.innerHTML = lines.join("") + renderSupportWarnings(result.support_warnings);
}

/** How often an open wait popup asks whether a place is free. */
export const PLACES_POLL_MS = 15000;

let placesPollTimer = null;
/** Bumped on every open and close, so a late answer for an old popup is dropped. */
let waitGeneration = 0;

function closeWaitPopup(root) {
  waitGeneration += 1;
  clearTimeout(placesPollTimer);
  const popup = $(root, "#wait-popup");
  if (popup) popup.hidden = true;
}

/** Say why the start was refused and keep asking until closed or started.
 * `noBuddy` keeps an earlier "Start without a buddy", `waiting` an earlier
 * "Wait for a buddy". The form is not touched. */
function openWaitPopup(root, handlers, refused, noBuddy, waiting) {
  closeWaitPopup(root);
  const generation = waitGeneration;
  const buddy = !noBuddy && seatWantsBuddy(root, "you");
  let places = refused;
  const restart = (withoutBuddy) => {
    closeWaitPopup(root);
    startGame(root, handlers, withoutBuddy, waiting).catch((e) => {
      const err = $(root, "#start-error");
      if (err) err.textContent = e.message;
    });
  };
  const actions = {
    start: () => restart(noBuddy),
    start_without_buddy: () => restart(true),
    wait: () => {
      waiting = true;
      render();
    },
  };
  const render = () => {
    const view = waitPopupModel(places, waiting);
    $(root, "#wait-text").textContent = view.text;
    $(root, "#wait-detail").textContent = view.detail;
    for (const [sel, button] of [["#wait-main", view.main], ["#wait-second", view.second]]) {
      const el = $(root, sel);
      el.hidden = !button;
      el.textContent = button ? button.label : "";
      el.onclick = button ? actions[button.action] : null;
    }
  };
  const poll = () => {
    placesPollTimer = setTimeout(async () => {
      try {
        const answer = await api("GET", `${lobbyBase()}/places${buddy ? "?buddy=true" : ""}`);
        if (generation !== waitGeneration) return;
        places = answer;
        render();
      } catch (e) {
        console.error(`could not ask for a free place: ${e.message}`);
        if (generation !== waitGeneration) return;
      }
      poll();
    }, PLACES_POLL_MS);
    // Node only, as for the recording re-poll below.
    if (typeof placesPollTimer.unref === "function") placesPollTimer.unref();
  };
  $(root, "#wait-close").onclick = () => closeWaitPopup(root);
  render();
  $(root, "#wait-popup").hidden = false;
  const close = $(root, "#wait-close");
  if (typeof close.focus === "function") close.focus();
  poll();
}

/** A second click while a start is under way is ignored: its refusal would
 * open the popup, and keep polling, behind the game the first one opened. */
let startInFlight = false;

async function startGame(root, handlers, noBuddy = false, waiting = false) {
  if (startInFlight) return;
  startInFlight = true;
  try {
    await createGame(root, handlers, noBuddy, waiting);
  } finally {
    startInFlight = false;
  }
}

async function createGame(root, handlers, noBuddy, waiting) {
  const err = $(root, "#start-error");
  if (err) err.textContent = "";
  const youText = $(root, "#you-text").value;
  const aiText = $(root, "#ai-text").value;
  const youName = $(root, "#you-name").value.trim() || "you";
  const aiName = $(root, "#ai-name").value.trim() || "claude";
  if (youName === aiName) {
    if (err) err.textContent = "the two players need different names";
    return;
  }
  const buddy = !noBuddy && seatWantsBuddy(root, "you");
  // Both at once: the two validations are independent, write to different
  // panels, and each can still cost a round trip per uncached card.
  const [youResult, aiResult] = await Promise.all([
    validateAndReport(root, "you"),
    validateAndReport(root, "ai"),
  ]);
  if (!youResult || !youResult.valid || !aiResult || !aiResult.valid) {
    // Touch screens fold the errors away: open what holds them.
    for (const [seat, result] of [["you", youResult], ["ai", aiResult]]) {
      const details = !result?.valid && $(root, `#${seat}-text`).closest?.("details");
      if (details) details.open = true;
    }
    if (err) err.textContent = "fix the decklist errors above before starting";
    return;
  }
  const seedEl = $(root, "#seed");
  const seedRaw = seedEl ? seedEl.value : "";
  const body = {
    players: [
      seatEntry({
        username: youName,
        decklistText: youText,
        ai: SEAT_IS_AI.you,
        buddy,
      }),
      seatEntry({
        username: aiName,
        decklistText: aiText,
        ai: SEAT_IS_AI.ai,
        buddy: seatWantsBuddy(root, "ai"),
      }),
    ],
  };
  if (seedRaw) body.seed = parseInt(seedRaw, 10);
  let created;
  try {
    created = await api("POST", `${lobbyBase()}/games`, body);
  } catch (e) {
    // The other 409s (the live-game cap) carry a plain sentence.
    if (e.status === 409 && e.detail && e.detail.reason) {
      openWaitPopup(root, handlers, e.detail, noBuddy, waiting);
    } else if (err) {
      err.textContent = e.message;
    }
    return;
  }
  const uid = created.seat_uids[youName];
  const aiUid = created.seat_uids[aiName];
  // Fire-and-forget, exactly like the old code: the pregame is playable the
  // instant the game exists (`ai_pregame.py` makes the bot seat's CR
  // 103.5/103.6 default moves until its agent picks up), and the game
  // screen's own poll loop reads this seat's status independently once it is
  // up - so nothing here needs to await this call or render its result.
  api("POST", `${lobbyBase()}/games/${created.game_id}/ai-seat/start`, { uid: aiUid }).catch((e) => {
    console.error(`could not start the AI seat: ${e.message}`);
  });
  handlers.startGame({ game_id: created.game_id, uid, aiUid });
  // Refresh the table too - not awaited, since `handlers.startGame` has
  // already moved on to the game screen: this only makes sure the row is
  // there and current the next time the lobby is shown (`app.js`'s own
  // `startGame` is what actually saves this game to `mcm.games.v1`).
  refreshGames(root, handlers).catch((e) => console.error(e));
}

/** Whether each picker's seat is an AI seat. The one place that fact lives
 * on this page: `startGame` sends it as each entry's `ai`, and both the
 * buddy controls (`syncBuddyControls`) and the buddy field of the request
 * (`seatEntry`) are decided from it - so a buddy can never be offered on, or
 * sent for, the seat the server would refuse one on. */
const SEAT_IS_AI = { you: false, ai: true };

/** Whether `seat`'s picker has its buddy toggle checked. Only a request -
 * `seatEntry` still drops it on an AI seat. */
function seatWantsBuddy(root, seat) {
  const toggle = $(root, `#${seat}-buddy`);
  return Boolean(toggle && toggle.checked);
}

/** Enables `#<seat>-buddy` from `buddyControlState`: the toggle never on an
 * AI seat. */
function syncBuddyControls(root, seat) {
  const toggle = $(root, `#${seat}-buddy`);
  if (!toggle) return;
  const state = buddyControlState({ ai: SEAT_IS_AI[seat] });
  toggle.disabled = state.toggleDisabled;
  if (state.toggleDisabled) toggle.checked = false;
}

function currentStorage() {
  return typeof localStorage !== "undefined" ? localStorage : null;
}

/** "pending" (still in CR 103.5/103.6's pregame - `booted_game`'s own boot
 * leaves a game resting at turn 0 until both seats clear it), "playing",
 * "recording" (finished, but its review is still awaited -
 * `decks_api.LobbyGameSummary.post_game_work`), "over" (finished - a winner or
 * a draw), "ended" (this browser ended it from the lobby: soft-deleted
 * server-side, unplayable, still reviewable), or "unopenable" (the server
 * has this game but says this build cannot decode its snapshot -
 * `row.unloadable` carries the engine's own reason, which the cell's `title`
 * shows).
 *
 * Checked in order: "unopenable" and "ended" are facts about whether the
 * game can be read or is even still live at all, so both are decided before
 * anything below them - including "recording" - is knowable. "recording" is
 * then checked ahead of plain "over": both need `row.over`, and the only
 * thing that tells them apart is whether the pod has released itself yet. */
function gameState(row) {
  if (row.unloadable) return "unopenable";
  if (row.archived) return "ended";
  if (row.over && row.postGameWork) return "recording";
  if (row.over) return "over";
  if (row.turn === 0) return "pending";
  return "playing";
}

/** Whether this row may open the post-game review.
 *
 * The review shows both seats' plans and their per-action reasoning, which
 * is the whole point once a game is finished and would be handing one seat
 * the other's plan while it is still being played. So the door is only ever
 * on a game the lobby already knows is finished - `is_over` from the server,
 * or a game this browser ended. `GET .../review`'s own 409 is the second
 * line of defence, never the only one.
 *
 * A row this build cannot decode is the one case where `over` cannot answer
 * it: `is_over` is a fact about a board nobody here can read, so the server
 * leaves it `false` and says separately whether the *ledger* recorded this
 * game ending (`recordedEnding`, the `game_over` row's own `seq`). That is
 * what the review itself is rebuilt from, so it is exactly the right
 * question to ask - the button is offered when the answer is yes and the
 * page will read, and withheld when it is no and the route would refuse.
 * Never offered on the strength of `unloadable` alone: an undecodable game
 * that is still being played is still being played. */
function reviewable(row) {
  if (row.unloadable) return row.recordedEnding !== null && row.recordedEnding !== undefined;
  return Boolean(row.over || row.archived);
}

/** `tbody.replaceChildren()` on a real DOM; falls back to reassigning
 * `.children` for the plain fake DOM `tests/test_ui_lobby.py` uses, which
 * has neither `replaceChildren` nor `removeChild`. A real `<tbody>`'s
 * `.children` has no setter (an ES module always runs in strict mode, so
 * that assignment would throw `TypeError`) - `replaceChildren` is tried
 * first for exactly that reason, and it is the one real browsers actually
 * have. */
function clearChildren(el) {
  if (typeof el.replaceChildren === "function") el.replaceChildren();
  else el.children = [];
}

function renderGamesTable(root, handlers, rows) {
  const tbody = $(root, "#games-tbody");
  if (!tbody) return;
  clearChildren(tbody);
  for (const row of rows) {
    const tr = document.createElement("tr");
    const opponentTd = document.createElement("td");
    opponentTd.textContent = row.opponent || "(unknown)";
    // A short, stable id (the first 8 hex chars of the `uuid4().hex` game
    // id - the same prefix a human already sees in server logs and the
    // game's own URL) and a relative "when". Two games against the same
    // opponent on the same decks used to render identically; this is what
    // tells them apart, and the full id/timestamp are in each cell's
    // `title` for the rare case even that is not enough.
    const gameTd = document.createElement("td");
    gameTd.className = "game-id";
    gameTd.textContent = shortGameId(row.gameId);
    if (row.gameId) gameTd.setAttribute("title", row.gameId);
    const startedTd = document.createElement("td");
    const when = rowTimestamp(row);
    startedTd.textContent = when ? relativeTime(when) : "-";
    if (when) {
      startedTd.setAttribute("title", `${row.archived ? "ended" : "started"} ${when}`);
    }
    const turnTd = document.createElement("td");
    turnTd.textContent = `${row.turn ?? "-"} / ${row.phase || "-"}`;
    const agentTd = document.createElement("td");
    agentTd.textContent = row.model ? `${row.model} / ${row.effort || "high"}` : "-";
    const stateTd = document.createElement("td");
    const state = gameState(row);
    // "recording" reads as its own sentence, not the bare state word every
    // other row gets - it is the one state that offers nothing to click, so
    // the cell is the only place left to say what is actually happening.
    stateTd.textContent =
      state !== "recording" ? state : sessionMode ? "reviewing..." : "recording plays...";
    // A pill, not plain text - so the one row that can actually be acted on
    // right now (`playing`) reads differently at a glance from a finished,
    // ended, or unreadable one, the same idiom `render/panels.js` already
    // uses for the AI-seat pill (`pill ${bad ? "bad " : ""}state-${state}`).
    // `ok`/`bad` reuse the meanings those colors already carry elsewhere in
    // this page (the connection pill): green for "this is live", red for
    // "this is a problem". Pending/over/ended stay a plain, uncolored pill.
    stateTd.className = `pill state-${state}${state === "playing" ? " ok" : ""}${
      state === "unopenable" ? " bad" : ""
    }`;
    // The engine's own refusal, where a human will actually read it. The
    // lobby is the only place this game is still visible at all, so if the
    // reason is not here it is nowhere.
    if (row.unloadable) stateTd.setAttribute("title", row.unloadable);
    const actionsTd = document.createElement("td");
    // "recording" offers nothing to click at all: the pod is still writing
    // its guides/reflection, Open would race a board that is about to be
    // archived out from under it, and Replay/Forget both assume the
    // pod has already released itself. `state` alone decides every branch
    // below - `row.archived`/`row.over` are what `gameState` computed it
    // from, not a second, independent gate.
    if (state !== "recording") {
      if (state === "pending" || state === "playing" || state === "unopenable") {
        // No Open on a game the server cannot decode: it would fetch the
        // board and get a 409 back (`app._game_unloadable`) every single
        // time. End stays, and is the only thing that helps - it is also
        // what gives the slot back, since the server counts such a row
        // against `MAX_LIVE_GAMES` rather than assuming an unreadable game
        // is over.
        if (state !== "unopenable") {
          const openBtn = document.createElement("button");
          openBtn.textContent = "Open";
          openBtn.addEventListener("click", () => {
            handlers.startGame({ game_id: row.gameId, uid: row.myUid, aiUid: row.aiUid });
          });
          actionsTd.appendChild(openBtn);
        }
        const endBtn = document.createElement("button");
        endBtn.textContent = "End";
        endBtn.className = "danger";
        endBtn.addEventListener("click", () => {
          endGame(root, handlers, row).catch((e) => console.error(e));
        });
        actionsTd.appendChild(endBtn);
      }
      // The replay's door - only on a finished game, and only when the page
      // that mounted this lobby actually has somewhere to send it.
      if (reviewable(row) && handlers.showReplay) {
        const reviewBtn = document.createElement("button");
        reviewBtn.textContent = "Replay";
        reviewBtn.className = "primary";
        // What the reader is about to get, said before they click it: for a
        // game whose board this build cannot decode, the whole page is
        // rebuilt from the recorded ledger (`review.py`), and the page says
        // so too.
        reviewBtn.title = row.unloadable
          ? "Step through what the agent said and what happened next - rebuilt from the recorded ledger, because this build cannot decode this game's saved board"
          : "Step through what the agent said and what happened next";
        reviewBtn.addEventListener("click", () => {
          handlers.showReplay({ gameId: row.gameId, uid: row.myUid });
        });
        actionsTd.appendChild(reviewBtn);
      }
      if (row.archived) {
        const forgetBtn = document.createElement("button");
        forgetBtn.textContent = "Forget";
        forgetBtn.className = "ghost";
        forgetBtn.title = "Drop this game from this browser's list - the review goes with it";
        forgetBtn.addEventListener("click", () => {
          const storage = currentStorage();
          saveGames(storage, dropSavedGame(loadSavedGames(storage), row.gameId));
          refreshGames(root, handlers).catch((e) => console.error(e));
        });
        actionsTd.appendChild(forgetBtn);
      } else if (state === "over") {
        // A released row - the pod has already archived nothing, so unlike
        // the already-archived Forget above, this one has to ask the server
        // to soft-archive the game itself before dropping it. See
        // `forgetGame`'s own docstring for why a 404 counts as success too.
        const forgetBtn = document.createElement("button");
        forgetBtn.textContent = "Forget";
        forgetBtn.className = "ghost";
        forgetBtn.title =
          "Archive this game and drop it from this browser's list - the review goes with it";
        forgetBtn.addEventListener("click", () => {
          forgetGame(root, handlers, row).catch((e) => console.error(e));
        });
        actionsTd.appendChild(forgetBtn);
      }
    }
    for (const cell of [opponentTd, gameTd, startedTd, turnTd, agentTd, stateTd, actionsTd]) {
      tr.appendChild(cell);
    }
    tbody.appendChild(tr);
  }
}

/** End game: only mark `row` ended in `mcm.games.v1` (and refresh the table)
 * once the server has actually agreed to it. A refused or unreachable
 * `DELETE` (the uid is stale, the game is already gone some other way, the
 * network drops) must leave the row exactly where it was - marking it first
 * and finding out the delete failed after the fact would make the lobby show
 * a game that is still live as finished, and offer its plans for reading
 * while it is still being played.
 *
 * The entry is *kept*, stamped `endedAt`, rather than dropped. `DELETE
 * /api/lobby/games/{id}` is a soft delete (`games.archived_at`) precisely so
 * a finished game stays reviewable, and the review needs a seat uid that
 * only this browser holds - throwing the entry away here would make the
 * server's archive unreachable forever. The row's own Forget button is what
 * drops it, deliberately, when a person means to. */
async function endGame(root, handlers, row) {
  try {
    await api("DELETE", `${lobbyBase()}/games/${row.gameId}?uid=${encodeURIComponent(row.myUid)}`);
  } catch (e) {
    console.error(`could not end game vs ${row.opponent || row.gameId}: ${e.message}`);
    const err = $(root, "#start-error");
    if (err) err.textContent = `could not end the game vs ${row.opponent || row.gameId}: ${e.message}`;
    return;
  }
  const storage = currentStorage();
  const saved = loadSavedGames(storage);
  const entry = saved.find((g) => g.gameId === row.gameId) || { gameId: row.gameId };
  saveGames(
    storage,
    upsertSavedGame(saved, {
      ...entry,
      uid: entry.uid || row.myUid,
      aiUid: entry.aiUid || row.aiUid,
      // Kept because the server will not tell us again: an archived game is
      // filtered out of `GET /api/lobby/games`, so the row's own name for
      // the opponent (and the agent it was played against) has to survive
      // here or the ended row has nothing to identify itself by.
      opponent: entry.opponent || row.opponent || null,
      model: entry.model || row.model || null,
      effort: entry.effort || row.effort || null,
      turn: row.turn === undefined ? null : row.turn,
      endedAt: new Date().toISOString(),
    })
  );
  await refreshGames(root, handlers);
}

/** Forget a released, finished row (`gameState`'s "over": `postGameWork` has
 * gone false) - the row `endGame`'s own Forget/End never touches, since it
 * is not archived yet. Unlike the already-archived row's Forget (local-only,
 * see `renderGamesTable`), this one has to make the game actually go away
 * server-side first: `DELETE /api/lobby/games/{id}?uid=`, the very same
 * soft-archive `endGame` performs.
 *
 * A 404 counts as success here, which `endGame` does not have to consider -
 * another tab's own End or Forget, or the pod's own bounded backstop, may
 * have archived this exact game between this row rendering and the click
 * landing, and Forget wants the same outcome either way: gone from this
 * browser's own list. Any other error leaves the row exactly where it was
 * and says why in `#start-error`, same as `endGame`.
 *
 * The entry is *dropped outright* here, never kept as an ended one the way
 * `endGame` keeps it - a released row already carries everything `mcm.
 * games.v1` would otherwise need to remember (this browser was still
 * showing it seconds ago), and the person clicking Forget rather than
 * Replay has already said they do not want it kept for review. */
async function forgetGame(root, handlers, row) {
  try {
    await api("DELETE", `${lobbyBase()}/games/${row.gameId}?uid=${encodeURIComponent(row.myUid)}`);
  } catch (e) {
    if (e.status !== 404) {
      console.error(`could not forget game vs ${row.opponent || row.gameId}: ${e.message}`);
      const err = $(root, "#start-error");
      if (err) {
        err.textContent = `could not forget the game vs ${row.opponent || row.gameId}: ${e.message}`;
      }
      return;
    }
  }
  const storage = currentStorage();
  saveGames(storage, dropSavedGame(loadSavedGames(storage), row.gameId));
  await refreshGames(root, handlers);
}

/** How long between re-polls while any row is "recording" (`gameState`) -
 * about 10s, the same order of magnitude as the pod's own reflection ->
 * review -> handover round trip, so a page left open notices the moment it
 * releases without hammering `GET /api/lobby/games` the way the in-game
 * board poll (`app.js`'s `POLL_MS`, 1.2s) needs to. */
export const RECORDING_POLL_MS = 10000;

/** The one pending recording re-poll, or `null` when none is scheduled -
 * `refreshGames` is the only thing that ever reads or writes it, so a
 * second `refreshGames` (Open, End, Forget, the initial mount) never stacks
 * a second timer on top of one already ticking down. */
let recordingPollTimer = null;

/** Ask the server for the game list, join it with `mcm.games.v1`, and render
 * the rows - the "on mount and after Start/End" refresh the lobby's game
 * list gets.
 *
 * Every saved uid (both seats, not only this browser's own) goes into the
 * `uids` query so `list_lobby_games`'s own filter includes this browser's
 * seat in the `seats` it hands back for each game (`lobbyViewModel` needs at
 * least one seat present to know who "you" are in that game).
 *
 * **The call happens even with nothing saved**, and this is the cross-device
 * fix. It used to short-circuit to an empty table in that case, on the
 * reasoning that the server could only ever answer about uids this browser
 * presented - which was true, and is what pinned the list to the browser
 * instead of to the person. It no longer holds: a request carrying the
 * logged-in user's bearer token is answered with that user's own games and
 * their full `seats` map, no `uids` needed. So a second computer, whose
 * `localStorage` is empty, now sees and can open every game the person
 * started on the first one.
 *
 * Nothing changes for the anonymous/dev path (`mise run dev`, the test
 * server, a deployment with no OIDC configured): the server answers with
 * `seats: {}` for games this caller holds nothing for, and `lobbyViewModel`
 * drops exactly those rows - the same empty table as before, reached by
 * asking rather than by assuming. */
async function refreshGames(root, handlers) {
  const storage = currentStorage();
  const saved = loadSavedGames(storage);
  const uids = [...new Set(saved.flatMap((g) => [g.uid, g.aiUid]).filter(Boolean))];
  const path = uids.length
    ? `${lobbyBase()}/games?uids=${encodeURIComponent(uids.join(","))}`
    : `${lobbyBase()}/games`;
  let games;
  try {
    ({ games } = await api("GET", path));
  } catch (e) {
    console.error(`could not load the game list: ${e.message}`);
    return;
  }
  const rows = lobbyViewModel(games, saved);
  renderGamesTable(root, handlers, rows);
  // (f): while any row is recording, keep asking - and stop the moment a
  // refresh (this poll firing, or Open/End/Forget triggering one sooner)
  // finds none left. A pending timer is cleared before either branch below
  // runs, never left ticking down underneath a fresh one.
  if (recordingPollTimer !== null) {
    clearTimeout(recordingPollTimer);
    recordingPollTimer = null;
  }
  if (rows.some((row) => gameState(row) === "recording")) {
    recordingPollTimer = setTimeout(() => {
      recordingPollTimer = null;
      refreshGames(root, handlers).catch((e) => console.error(e));
    }, RECORDING_POLL_MS);
    // Node (the test harness under `tests/ui_node.py`, which runs this exact
    // module with no page ever unloading) keeps its event loop - and so the
    // process - alive for as long as a timer is pending; a browser tab has
    // no such thing to guard, and `unref` does not exist there, which is
    // exactly why this is checked before it is called rather than assumed.
    if (recordingPollTimer && typeof recordingPollTimer.unref === "function") {
      recordingPollTimer.unref();
    }
  }
}

/** Mount the lobby into `root`: load the bundled deck list into both
 * selects, wire each seat's bundled-deck/upload/paste/validate controls,
 * wire `#start-game` to validate both decks and, on success, call
 * `handlers.startGame({game_id, uid, aiUid})`, and render the games table
 * (`#games-tbody`) from `mcm.games.v1` joined against the server. `store` is
 * accepted for signature parity with the other `mount*` modules; the lobby
 * itself has no store-driven rendering of its own - everything it reads and
 * writes lives on the lobby's own form fields and on `localStorage`.
 *
 * Returns `{refresh}` - `refresh()` re-reads `mcm.games.v1` and re-renders
 * the table, for `app.js`'s `leaveGame` to call when a player returns to the
 * lobby from a game that may have moved on since the table was last drawn. */
export function mountLobby(root, store, handlers) {
  loadBundledDecks(root).catch((e) => console.error(e));
  loadSeatPairs(root)
    // The table may have been drawn before the mode was known.
    .then(() => (sessionMode ? refreshGames(root, handlers) : null))
    .catch((e) => console.error(e));
  wireDeckPicker(root, "you");
  wireDeckPicker(root, "ai");
  if (touchUi()) {
    mountTouchDeck(root, "you");
    mountTouchDeck(root, "ai");
    mountTouchFooter(root);
  }
  for (const seat of Object.keys(SEAT_IS_AI)) {
    const toggle = $(root, `#${seat}-buddy`);
    if (!toggle) continue;
    toggle.addEventListener("change", () => syncBuddyControls(root, seat));
    syncBuddyControls(root, seat);
  }
  const startBtn = $(root, "#start-game");
  if (startBtn) {
    startBtn.addEventListener("click", () => {
      startGame(root, handlers).catch((e) => {
        const err = $(root, "#start-error");
        if (err) err.textContent = e.message;
      });
    });
  }
  // Capturing and stopped here, as `zone_viewer.js` does, so `app.js`'s own
  // Escape does not also fire.
  (root.ownerDocument || root).addEventListener?.(
    "keydown",
    (event) => {
      const popup = $(root, "#wait-popup");
      if (event.key !== "Escape" || !popup || popup.hidden) return;
      closeWaitPopup(root);
      event.preventDefault?.();
      event.stopImmediatePropagation?.();
    },
    true
  );
  refreshGames(root, handlers).catch((e) => console.error(e));
  return { refresh: () => refreshGames(root, handlers) };
}
