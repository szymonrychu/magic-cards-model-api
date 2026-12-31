// Every action of a game goes through here, whoever starts it: a tap, a key or
// an agent. No page access. Its guards: a read that
// overlaps our own request is dropped, an older read never overwrites a newer
// one, an answer about a changed announcement is dropped, the same request is
// not sent twice, and a paused question is remembered. Nothing here passes on
// its own: the server does that (task B4, `rules.ts`).
import * as costs from "./costs";
import { legalSplit } from "./damage";
import type { ActionRow, Affordance, Board, Card, LogPage, Outcome, PlayPermission, Question } from "../api/types";
import { actions, type Action, type BeginExtra } from "../logic/actions";
import { advice as adviceModel, config, http, type Advice } from "../logic/api";
import { combat, type CombatDraft } from "../logic/combat";
import { control } from "../logic/control";
import { decisions, type DecisionDraft, type ViewModel } from "../logic/decisions";
import { mana } from "../logic/mana";
import { menus, type MenuItem, type PermanentMenuPlan } from "../logic/menus";
import { priority } from "../logic/priority";
import { targeting } from "../logic/targeting";
import { noRules } from "../log/sentences";
import { mainAction } from "./main";
import { keepOrder } from "./order";
import { planHandCard, planPermanent, planPin, planPinnedAbility, type PinPlan } from "./plans";
import { localRules, type PassRules, type PassUntil } from "./rules";
import { pollingSource, type BoardSink, type SourceFactory } from "./source";
import { createGate, createStore, emptyState, type State, type Ticket } from "./store";

export type ControllerOptions = {
  gameId: string;
  uid: string | null;
  aiUid?: string | null;
  source?: SourceFactory;
  rules?: PassRules;
  /** The player uses a finger: an X or a mode then waits for Cast. */
  finger?: () => boolean;
  /** The keep priority key is held. */
  heldKeep?: () => boolean;
  /** An action of ours was refused. */
  onRefused?: () => void;
};

/** The questions answered by picking offered cards or targets. */
const PICKING = ["choose_targets", "choose_cards", "dredge"];
export const DOUBLE_CLICK_MS = 500;
export const UNSEEN_MS = 400;
/** The longest the first board waits for the passing to be read. */
export const FIRST_READ_MS = 1500;
/** An action that has not answered by now is given up, never sent again. */
export const SEND_MS = 15_000;
/** "2 Plains, Forest": equal names are counted. */
function counted(names: string[]) {
  const times = new Map<string, number>();
  for (const name of names) times.set(name, (times.get(name) ?? 0) + 1);
  return [...times].map(([name, n]) => (n > 1 ? `${n} ${name}` : name)).join(", ");
}
const NO_ANSWER = "No answer. Look at the board before you try again.";
/** A cost that can not be taken back. */
const GIVES_UP = /sacrifice (this|it\b|~)|pay (\d+|x) life/i;

const unreadLimit = (ability: { restriction?: { understood: boolean } | null }) => ability.restriction?.understood === false;
const refused = (res: Outcome) => res.allowed === false || res.accepted === false;
const generationOf = (question: Question | null | undefined) => question?.generation ?? null;

type Cycler = { index: number; cost: string; sacrifice?: { count: number; candidates: { id: string; name: string }[] } | null };

export function createController(options: ControllerOptions) {
  const { gameId, uid, aiUid = null, finger = () => false } = options;
  const rules = options.rules ?? localRules(null);
  const store = createStore(emptyState());
  const gate = createGate();
  const inFlight = new Set<string>();
  let noticeId = 0;
  let menuToken = 0;
  let menuRun: ((key: string) => unknown) | null = null;
  let autoCombat: number | null = null;
  let autoForced: number | null = null;
  let draftGeneration: number | null = null;
  let castNumber = 0;
  let stopped = false;
  let tapped = { id: "", at: 0 };

  const state = () => store.get();
  const set = (patch: Partial<State>) => store.set(patch);
  const dropRules = rules.subscribe(() => set({}));
  /** The second click of a double click: it neither cancels nor pins. */
  function doubled(id: string) {
    const again = tapped.id === id && Date.now() - tapped.at < DOUBLE_CLICK_MS;
    tapped = { id, at: Date.now() };
    return again;
  }
  /** A window of the page lies over the game. */
  let covered = () => false;
  /** A request is on its way, or a window is open. */
  const blocked = () => state().busy > 0 || covered();
  /** The one guard of a pass and a run: why none may be sent now, or null. */
  function held(): string | null {
    if (state().action || state().ask) return "Finish or cancel the cast first.";
    if (state().busy > 0) return "Wait: the last action is on its way.";
    return covered() ? "Close the window first." : null;
  }
  rules.attach?.({
    held,
    say: (text) => notify(text),
    shown: () => {
      const seen = JSON.stringify(state().board);
      return {
        seq: shownSeq,
        unchanged: async () => {
          await refresh();
          return JSON.stringify(state().board) === seen;
        },
      };
    },
  });
  /** A second tap on Stop, or one just as a run ends, must not pass. */
  let stopShown = false;
  let calmUntil = 0;
  /** The second tap of a double tap on the main button must not stop the run the first began. */
  let stopFrom = 0;
  store.subscribe(() => {
    const running = rules.running() !== null;
    if (stopShown && !running) calmUntil = Date.now() + 400;
    stopShown = running;
  });

  /** A second tap or key must not answer what the player has not seen yet. */
  let unseenUntil = 0;
  let lastAsked: number | null = null;
  let dealt: string | null = null;
  let looked = false;
  store.subscribe(() => {
    const b = state().board;
    if (!b) return;
    const asking = question();
    // one for the opponent puts nothing under our finger
    const generation = mine(asking) ? generationOf(asking) : null;
    const you_ = b.you ?? "";
    const hand = b.pregame
      ? JSON.stringify([b.pregame.step, b.pregame.opening_hand_actor, b.pregame.mulligans_taken?.[you_], b.hands[you_]?.map((c) => c.id)])
      : null;
    // the first board of a page replaced nothing under a finger
    if (looked && ((generation !== null && generation !== lastAsked) || (hand !== null && hand !== dealt))) {
      unseenUntil = Date.now() + UNSEEN_MS;
    }
    [looked, lastAsked, dealt] = [true, generation, hand];
  });
  const unseen = () => Date.now() < unseenUntil;

  function notify(text: string | null | undefined) {
    if (!text) return;
    const plain = noRules(text);
    const said = plain[0].toUpperCase() + plain.slice(1);
    set({ notices: [...state().notices, { id: (noticeId += 1), text: said }].slice(-5) });
  }

  // ---- the question standing, the board as the actions see it ------------

  /** The question to answer: the board's, or the one a command of ours paused
   * on when the board read does not show it yet. */
  function question(): Question | null {
    const read = state().board?.pending_decision ?? null;
    const paused = state().pause;
    if (paused && (!read || paused.generation > (generationOf(read) ?? -1))) return paused.pending;
    return read;
  }

  function board(): Board | null {
    const current = state().board;
    return current && { ...current, pending_decision: question() };
  }

  const you = () => state().board?.you ?? "";
  const mine = (pending: Question | null): pending is Question =>
    Boolean(pending && state().board && control.decisionIsMine(state().board!, pending));

  function findCard(id: string): { card: Card; permission?: PlayPermission } | null {
    const b = state().board;
    if (!b) return null;
    const zones = [
      ...Object.values(b.hands),
      b.known_cards?.[b.you ?? ""]?.hand ?? [],
      b.battlefield,
      b.stack as unknown as Card[],
    ];
    for (const cards of zones) {
      const card = cards.find((c) => c.id === id);
      if (card) return { card };
    }
    const permission = Object.values(b.play_permissions)
      .flat()
      .find((p) => p.card.id === id);
    if (permission) return { card: permission.card, permission };
    const rest = [b.exile, b.command, ...Object.values(b.graveyards)].flat();
    const card = rest.find((c) => c.id === id);
    return card ? { card } : null;
  }

  // ---- reading -----------------------------------------------------------

  function settle(seq: number) {
    const { pause, board: read } = state();
    if (!pause || seq <= pause.readSeq) return;
    if (generationOf(read?.pending_decision) !== pause.generation) set({ pause: null });
  }

  /** A draft belongs to one question. */
  function newDraft() {
    const generation = generationOf(question());
    if (generation === draftGeneration) return;
    draftGeneration = generation;
    const asking = question();
    const draft: DecisionDraft = mine(asking) && asking.kind === "assign_combat_damage" ? { damage: legalSplit(asking) } : {};
    set({ decisionDraft: draft, combatDraft: {}, pendingBlocker: null, folded: false });
  }

  function onQuestion() {
    newDraft();
    void autoAnswer();
  }

  /** By read: the ledger position known before it was asked, never newer than
   * the board it brings. */
  const askedAt = new Map<number, number | undefined>();
  let shownSeq: number | undefined;

  function shown(ticket: Ticket) {
    shownSeq = askedAt.get(ticket.seq);
    for (const seq of askedAt.keys()) if (seq <= ticket.seq) askedAt.delete(seq);
    void rules.read?.();
  }

  const sink: BoardSink = {
    ticket() {
      const ticket = gate.ticket();
      askedAt.set(ticket.seq, rules.seq?.());
      return ticket;
    },
    board(ticket: Ticket, read: Board) {
      if (stopped || !gate.accept(ticket)) return false;
      set({ board: read, order: keepOrder(state().order, read), concedeArmed: false });
      settle(ticket.seq);
      shown(ticket);
      onQuestion();
      // what could pay may have left
      const action = state().action;
      if (action && costs.costsOf(action).length) void readAffordance();
      return true;
    },
    unchanged(ticket: Ticket) {
      if (stopped || !gate.accept(ticket)) return;
      settle(ticket.seq);
      shown(ticket);
      onQuestion();
    },
    since: () => state().log.lastSeq,
    log(ticket: Ticket, since: number, page: LogPage) {
      // A second read from the same `since` would append the entries twice.
      if (stopped || !gate.current(ticket) || since !== state().log.lastSeq) return;
      if (!page.log.length && page.last_seq === since) return;
      set({ log: { entries: [...state().log.entries, ...page.log], lastSeq: page.last_seq } });
    },
    connection(text: string) {
      if (!stopped && text !== state().connection) set({ connection: text });
    },
    playable(ticket: Ticket, playable: Record<string, string[]>) {
      if (stopped || !gate.current(ticket)) return false;
      set({ playable });
      return true;
    },
  };

  const source = (options.source ?? pollingSource(gameId, uid))(sink);
  const refresh = () => (rules.read ? rules.read().then(() => source.refresh()) : source.refresh());

  // ---- sending -----------------------------------------------------------

  const gamePath = (rest: string) => `${config.apiBase()}/games/${gameId}/${rest}`;

  function withSeat(path: string) {
    return /[?&]uid=/.test(path) || !uid ? path : http.withUid(path, uid);
  }

  /** The one way to ask the server anything that belongs to an action. `then`
   * runs before the same request may be sent again, so a second press cannot
   * act on a board that has not been read since the first. Null: not sent
   * (already in flight) or not answered. */
  async function send<T = Outcome>(
    method: string,
    path: string,
    body?: Record<string, unknown>,
    then?: (res: T) => unknown,
    unanswered?: () => void,
  ): Promise<T | null> {
    const url = withSeat(path);
    const key = `${method} ${url} ${JSON.stringify(body) ?? ""} ${generationOf(question())}`;
    if (stopped || inFlight.has(key)) return null;
    inFlight.add(key);
    gate.mutate();
    const submission = method !== "GET" && !body?.dry_run;
    if (submission) set({ busy: state().busy + 1 });
    try {
      let res: T;
      let timer: ReturnType<typeof setTimeout> | undefined;
      const late = new Promise<never>((_, fail) => (timer = setTimeout(() => fail(new Error(NO_ANSWER)), SEND_MS)));
      try {
        res = await Promise.race([http.api<T>(method, url, body), late]);
      } catch (error) {
        const failed = error as Error & { status?: number; body?: { expired?: boolean; stale?: boolean } };
        // A question the server dropped is a refusal, not a broken connection.
        if (failed.status !== 409 || !(failed.body?.expired === true || failed.body?.stale === true)) {
          if (failed instanceof http.AuthRequiredError) set({ connection: "signed out" });
          else {
            set({ connection: `error: ${failed.message}` });
            notify(failed.message);
          }
          unanswered?.();
          if (failed.message === NO_ANSWER) await refresh();
          return null;
        }
        res = failed.body as T;
        if (failed.body.expired) set({ pause: null });
      } finally {
        clearTimeout(timer);
      }
      if (stopped) return null;
      await then?.(res);
      return res;
    } finally {
      inFlight.delete(key);
      if (submission) set({ busy: state().busy - 1 });
    }
  }

  /** Remembers the question a command paused on; a completed one forgets it. */
  function notePause(res: Outcome) {
    if (refused(res)) return;
    const pending = res.pending_decision;
    set({
      pause:
        res.paused && pending && pending.generation !== null && pending.generation !== undefined
          ? { generation: pending.generation, pending, readSeq: gate.issued() }
          : null,
    });
    if (state().pause) newDraft();
  }

  /** What follows any answered action. */
  /** Said aloud: the reason of a refused action. */
  function refusal(reason: string | null | undefined) {
    options.onRefused?.();
    notify(reason);
  }

  async function settled(res: Outcome) {
    if (refused(res)) refusal(res.reason);
    else {
      notePause(res);
      const names = (res.tapped || []).map((t) => t.name).filter(Boolean);
      if (names.length) notify(`Tapped ${counted(names as string[])}`);
    }
    await refresh();
  }

  function act(route: string, body: Record<string, unknown>, then: (res: Outcome) => unknown = settled, unanswered?: () => void) {
    // what was said before goes with the next action
    set({ concedeArmed: false, notices: [] });
    // Nothing is acted on before there is a seat on a board.
    if (!you()) return;
    return send("POST", gamePath(route), body, then, unanswered);
  }

  // ---- menus -------------------------------------------------------------

  function closeMenu() {
    menuToken += 1;
    menuRun = null;
    set({ menu: null });
  }

  type MenuOptions = { direct?: boolean; enrich?: boolean };

  /** Offers `items` for a card. One item runs at once when the caller says so. */
  function openMenu(card: Card, items: MenuItem[], run: (key: string) => unknown, how: MenuOptions = {}): unknown {
    closeMenu();
    if (!items.length) return;
    if (items.length === 1 && how.direct) {
      if (how.enrich) void readRows(card);
      return run(items[0].key);
    }
    menuRun = run;
    const token = menuToken;
    set({ menu: { token, cardId: card.id!, title: card.name ?? "", items } });
    if (how.enrich) return enrichMenu(token, card, items);
  }

  /** The engine's rows for a card just tapped, kept for the cast strip (the
   * bounds of X, the price of each optional cost) whatever the menu does. */
  async function readRows(card: Card): Promise<ActionRow[] | null> {
    if (!uid) return null;
    try {
      const rows = await legalActions(false);
      set({ actionRows: { cardId: card.id!, rows } });
      return rows;
    } catch {
      // the rows of another card must not price this one
      set({ actionRows: null });
      return null;
    }
  }

  /** Adds what the engine says about cost and readability to an open menu. */
  async function enrichMenu(token: number, card: Card, items: MenuItem[]) {
    const rows = await readRows(card);
    const menu = state().menu;
    if (!rows || menu?.token !== token) return;
    set({ menu: { ...menu, items: menus.enrichItems(items, rows) } });
  }

  async function legalActions(candidates: boolean) {
    const query = `legal-actions?player=${encodeURIComponent(you())}${candidates ? "&candidates=true" : ""}`;
    const answer = await http.api<{ actions: ActionRow[]; last_seq: number }>("GET", withSeat(gamePath(query)));
    return Object.assign(answer.actions, { lastSeq: answer.last_seq });
  }

  function choose(key: string) {
    const item = state().menu?.items.find((i) => i.key === key);
    if (!item || item.disabled || !menuRun) return;
    const run = menuRun;
    closeMenu();
    return run(key);
  }

  // ---- taps --------------------------------------------------------------

  /** A tap on a card anywhere: hand, battlefield, another zone. `direct` plays
   * at once when there is exactly one way (a mouse click). */
  async function tapCard(id: string, how: { direct?: boolean } = {}) {
    if (doubled(id)) return;
    // while a question takes cards, a tap picks an offered one and does nothing
    // else, a cast waiting below it or not
    const asking = question();
    if (mine(asking) && PICKING.includes(asking.kind)) return void pickForQuestion(id);
    const announced = state().action;
    if (announced && costs.takes(announced, id)) return change(costs.toggle(announced, id));
    const b = board();
    const found = findCard(id);
    if (!b || !found) return;
    const { card, permission } = found;
    if (Object.values(b.hands).some((hand) => hand.some((c) => c.id === id))) return tapHand(card, how);
    if (b.battlefield.some((c) => c.id === id)) return tapPermanent(card, how);
    const targeting = state().action || (mine(question()) && question()!.kind === "choose_targets");
    if (targeting || !permission) return tapTarget(id);
    return openMenu(
      card,
      menus.permissionMenuItems(permission),
      (key) =>
        beginCast(card, {
          fromZone: permission.from_zone,
          spellFace: key.startsWith("cast:") ? key.slice("cast:".length) : null,
        }),
      { ...how, enrich: true },
    );
  }

  function tapHand(card: Card, how: { direct?: boolean }) {
    const plan = planHandCard(card, state().action);
    if (plan.kind === "cancel") return cancel();
    if (plan.kind === "target") return tapTarget(plan.id);
    const items = menus.handMenuItems(plan, card, control.actingForCard(state().board!, card));
    return openMenu(
      card,
      items,
      (key) => {
        if (key === "play") return playLand(card.id!);
        if (key === "cast") return beginCast(card, { plain: menus.listsEveryAlternative(card) });
        if (key.startsWith("alt:")) return beginCast(card, { altName: key.slice("alt:".length) });
        if (key.startsWith("cast:")) return beginCast(card, { spellFace: key.slice("cast:".length) });
        if (key.startsWith("cycle:")) return cycle(card, Number(key.slice("cycle:".length)));
        if (key.startsWith("special:")) return special(card.id!, key.slice("special:".length));
      },
      { ...how, enrich: true },
    );
  }

  function tapPermanent(card: Card, how: { direct?: boolean }) {
    // Tapping a source again takes back what it was tapped for.
    if (!state().action && !question() && card.tapped && undoable()?.permanents.includes(card.id!)) {
      return undo(card.id!);
    }
    const plan = planPermanent(card, state().action, board()!);
    if (plan.kind === "pin") return pinForCast(card);
    if (plan.kind === "pin_decision") return pinForQuestion(card);
    if (plan.kind === "target") return tapTarget(plan.id);
    if (plan.kind === "attack") return toggleAttacker(card);
    if (plan.kind === "block") return toggleBlock(card);
    if (plan.kind === "none") {
      closeMenu();
      return notify(plan.reason);
    }
    if (plan.kind === "menu" && (plan.equipment || plan.room || plan.levelUp || plan.reconfigure)) {
      return openPermanentMenu(card, plan, how);
    }
    // a finger sees what it gives up before it does
    const risky = finger() && (card.abilities ?? []).some((a) => GIVES_UP.test((a.cost ?? "").replaceAll(card.name, "~")));
    // nor is mana under a limit nobody could read made before that is said
    const unread = new Set((card.abilities ?? []).filter(unreadLimit).map((a) => `activate:${a.index}`));
    const items = menus
      .abilityMenuItems(plan, card)
      .map((item) => (unread.has(item.key) ? { ...item, sublabel: "This mana cannot be used: its limit could not be read" } : item));
    return openMenu(card, items, (key) => ability(card, key), {
      ...how,
      direct: how.direct && !risky && !unread.size,
      enrich: true,
    });
  }

  function ability(card: Card, key: string) {
    if (key === "crew") return beginTapping("crew", card);
    if (key === "station") return beginTapping("station", card);
    if (key.startsWith("activate:")) return beginActivate(card, Number(key.slice("activate:".length)));
  }

  /** Equip, unlock, level up and reconfigure are offered only when the engine
   * lists them now, so it is asked before the menu opens. */
  async function openPermanentMenu(card: Card, plan: PermanentMenuPlan, how: { direct?: boolean }) {
    closeMenu();
    const token = menuToken;
    let rows: Awaited<ReturnType<typeof legalActions>> = Object.assign([], { lastSeq: 0 });
    try {
      if (uid) rows = await legalActions(true);
    } catch {
      // offer what the card itself says
    }
    set({ actionRows: { cardId: card.id!, rows } });
    if (token !== menuToken) return;
    const own = rows.filter((row) => row.card_id === card.id) as Array<
      ActionRow & { door?: string; unattach?: boolean; targets?: { slots?: Array<{ candidates?: string[] }> } }
    >;
    const equip = own.find((row) => row.kind === "equip");
    const attach = own.find((row) => row.kind === "reconfigure" && !row.unattach);
    const offered: PermanentMenuPlan = {
      ...plan,
      equipment: Boolean(equip),
      doors: own.filter((row) => row.kind === "unlock_door").map((row) => row.door!),
      levelUp: own.some((row) => row.kind === "level_up"),
      attach: Boolean(attach),
      unattach: own.some((row) => row.kind === "reconfigure" && row.unattach),
    };
    const lastSeq = rows.lastSeq;
    const target = (row: typeof equip, items: (lines: string[]) => MenuItem[], route: string, verb: string) => {
      const lines = row?.targets?.slots?.[0]?.candidates ?? [];
      if (!lines.length) return notify(`${card.name} has no legal creature to ${verb}`);
      return openMenu(card, items(lines), (key) =>
        keyword(route, { card_id: card.id, target: key.slice("target:".length) }, lastSeq),
      );
    };
    return openMenu(
      card,
      menus.enrichItems(menus.abilityMenuItems(offered, card), rows),
      (key) => {
        if (key === "equip") return target(equip, menus.equipTargetMenuItems, "equip", "equip");
        if (key === "level_up") return keyword("level-up", { card_id: card.id }, lastSeq);
        if (key === "reconfigure") {
          return target(attach, menus.reconfigureTargetMenuItems, "reconfigure", "attach to");
        }
        if (key === "unattach") return keyword("reconfigure", { card_id: card.id }, lastSeq);
        if (key.startsWith("unlock:")) {
          return keyword("unlock-door", { card_id: card.id, door: key.slice("unlock:".length) }, lastSeq);
        }
        return ability(card, key);
      },
      how,
    );
  }

  /** A tap or a picker's choice while the question standing takes cards or
   * targets: toggles the pick, in order, up to the most it takes. */
  function pickForQuestion(id: string): boolean {
    const pending = question();
    if (!mine(pending) || !PICKING.includes(pending.kind)) return false;
    const targets = pending.kind === "choose_targets";
    const offered = targets ? (pending.targets ?? []).map((t) => t.id) : (pending.cards ?? []);
    if (!offered.includes(id)) return false;
    const key = targets ? "targets" : "card_ids";
    const max = pending.kind === "dredge" ? 1 : targets ? pending.target_maximum : pending.amount;
    setDraft({ [key]: decisions.toggleChoice(state().decisionDraft[key] as string[] | undefined, id, max) });
    return true;
  }

  /** A tap on a player or a stack object, or a card picked as a target. */
  function tapTarget(id: string) {
    const action = state().action;
    if (!action || mine(question())) return void pickForQuestion(id);
    if (action.kind === "crew") return change(actions.toggleCrewing(action, id));
    if (action.kind === "station") return change(actions.selectTapping(action, id));
    if (action.affordance && action.affordance.understood === false) {
      return set({ action: actions.addFreeTarget(action, id) });
    }
    // The candidates are still being read: queued, and replayed when they come.
    if (!action.slots.length && !action.affordance) return set({ action: actions.chooseTarget(action, id) });
    if (action.slots.some((s) => s.targets.includes(id))) return change(actions.chooseTarget(action, id));
    const index = actions.targetSlotIndex(action);
    const slot = action.slots[index];
    if (!slot) return;
    if (!targeting.canFill(action.affordance, slot, id)) return notify(`that is not a legal target for ${slot.label}`);
    return change({ ...action, slots: targeting.fill(action.slots, index, id) });
  }

  // ---- the cast strip ----------------------------------------------------

  function begin(kind: Action["kind"], card: Card, extra: BeginExtra = {}) {
    closeMenu();
    const action = actions.begin(kind, card, extra);
    // The server must not pass while the cast is being made.
    if (rules.running()) void rules.stop();
    if (options.heldKeep?.() && !rules.stops().keepPriorityByDefault) action.holdPriority = true;
    castNumber += 1;
    set({ action, preview: null, concedeArmed: false });
    return action;
  }

  function beginCast(card: Card, extra: BeginExtra) {
    begin("cast", card, extra);
    if (!actions.needsChoices(card, null, extra.spellFace) && !costs.printsCost(card, null)) return previewAndMaybeFire();
    return readAffordance();
  }

  function beginTapping(kind: "crew" | "station", card: Card) {
    begin(kind, card);
    return readAffordance();
  }

  function beginActivate(card: Card, index: number, color?: string): unknown {
    const colors = mana.colorChoices(card, index);
    // Which colour is asked before anything is sent: an ability with nothing
    // else to choose would otherwise fire without it.
    if (color === undefined && colors.length > 1 && card.abilities?.[index]?.is_mana_ability) {
      return openMenu(card, menus.manaMenuItems(colors), (key) =>
        beginActivate(card, index, key.slice("colour:".length)),
      );
    }
    let action = begin("activate", card, { abilityIndex: index });
    const chosen = color ?? (colors.length === 1 ? colors[0] : undefined);
    if (chosen !== undefined) {
      action = actions.chooseColor(action, chosen);
      set({ action });
    }
    const own = card.abilities![index];
    const nothingToAsk =
      (colors.length <= 1 || chosen !== undefined) && !(own.targeting as { targets_anything?: boolean })?.targets_anything && !own.needs_x;
    if ((!actions.needsChoices(card, index) || nothingToAsk) && !costs.printsCost(card, index)) return previewAndMaybeFire();
    return readAffordance();
  }

  async function readAffordance() {
    const action = state().action;
    if (!action || action.kind === "special") return;
    // what a cycling cost can sacrifice rides the card, not the affordances
    if (action.kind === "cycle") {
      set({ action: costs.prune({ ...action, affordance: cyclingCosts(action.cardId, action.abilityIndex!) }) });
      return previewAndMaybeFire();
    }
    if (action.kind === "cast" && !actions.modesReady(action)) return;
    const asked = actions.affordanceQuery(action);
    const query = new URLSearchParams({ player: control.actionPlayer(state().board!, action.card) });
    if (asked.ability_index !== undefined) query.set("ability_index", String(asked.ability_index));
    if (asked.modes) query.set("modes", asked.modes.join(","));
    if (asked.x_value !== undefined) query.set("x_value", String(asked.x_value));
    if (asked.spell_face !== undefined) query.set("spell_face", asked.spell_face);
    const affordance = await send<Affordance>("GET", gamePath(`affordances/${action.cardId}?${query}`), undefined, undefined, () => {
      const now = state().action;
      if (now?.cardId === action.cardId) set({ action: { ...now, error: "The costs could not be read. Cancel and try again." } });
    });
    if (!affordance) return;
    // Cancelled, another card, or X or a mode changed: that asked for its own.
    const now = state().action;
    if (!now || now.cardId !== action.cardId || JSON.stringify(actions.affordanceQuery(now)) !== JSON.stringify(asked)) {
      return;
    }
    set({ action: costs.prune(actions.withAffordance(now, affordance)) });
    await previewAndMaybeFire();
  }

  function bodyOf(action: Action, b: Board) {
    const body = actions.bodyFor(action, you(), mana.untappedSources(b, control.actionPlayer(b, action.card)));
    return costs.withCosts(body, action);
  }

  /** The current action, if it still asks what `body` asked. `b` is the board
   * the body was built from: a board read in between does not count. */
  function stillAsking(action: Action, body: Record<string, unknown>, b: Board) {
    const now = state().action;
    const same =
      now &&
      actions.endpointFor(now) === actions.endpointFor(action) &&
      JSON.stringify(bodyOf(now, b)) === JSON.stringify(body);
    return same ? now : null;
  }

  async function previewAndMaybeFire() {
    const action = state().action;
    if (!action) return;
    if (!costs.ready(action)) return set({ preview: null });
    const b = state().board!;
    const body = bodyOf(action, b);
    const probe = await send<Outcome>("POST", gamePath(actions.endpointFor(action)), { ...body, dry_run: true });
    const now = probe && stillAsking(action, body, b);
    if (!probe || !now) return;
    const preview = { tapped: probe.tapped || [] };
    if (probe.allowed === false) return set({ action: { ...now, error: probe.reason ?? null }, preview });
    set({ preview });
    if (now.kind !== "special" && waits(now)) return;
    await fire();
  }

  /** Whether it takes a press of the Cast button: what is given up is never
   * sent by the last tap, nor an X while it can still be changed, nor modes
   * while another can still be chosen. */
  function waits(action: Action) {
    const modes = action.kind === "cast" ? action.card.cast?.modes : null;
    return (
      actions.needsExplicitFire(action, finger()) ||
      actions.needsX(action) ||
      !!(modes && modes.maximum > modes.minimum) ||
      costs.costsOf(action).length > 0
    );
  }

  /** The cast that waits for keep priority to be set. */
  let keeping: number | null = null;

  /** The Cast (or Done) button. */
  async function fire() {
    const action = state().action;
    if (!action || !costs.ready(action) || keeping === castNumber) return;
    const b = state().board!;
    const body = bodyOf(action, b);
    const number = castNumber;
    const keep = action.holdPriority ?? (options.heldKeep?.() ? true : null);
    if (keep !== null) {
      keeping = number;
      set({ busy: state().busy + 1 });
      const kept = await keepOnce(keep);
      set({ busy: state().busy - 1 });
      keeping = null;
      // cancelled while it waited
      if (kept && number !== castNumber) void rules.keepNext?.(rules.stops().keepPriorityByDefault);
      if (!kept || number !== castNumber) return;
    }
    await act(actions.endpointFor(action).replace(/^\//, ""), body, async (res) => {
      if (refused(res)) {
        const now = stillAsking(action, body, b);
        if (now) set({ action: { ...now, error: res.reason ?? null } });
        return refusal(res.reason);
      }
      if (number === castNumber) set({ action: null, preview: null });
      await settled(res);
    }, () => {
      // it may have been done: the same press must not send it again
      if (number === castNumber) cancel();
    });
  }

  /** Keep priority set for one action; false, and said, when the server did not take it. */
  async function keepOnce(keep: boolean) {
    if (keep === rules.stops().keepPriorityByDefault) return true;
    const answer = await rules.keepNext?.(keep);
    if (answer && !answer.ok) notify("Keep priority was not set, so nothing was sent.");
    return !answer || answer.ok;
  }

  /** Shift held on an action that has no cast strip. */
  async function keepingPriority(run: () => unknown) {
    if (options.heldKeep?.() && !(await keepOnce(true))) return;
    return run();
  }

  function change(action: Action) {
    set({ action });
    return previewAndMaybeFire();
  }

  /** A choice of the cast strip that changes what is asked of the engine. */
  function announce(action: Action) {
    set({ action });
    return readAffordance();
  }

  function withAction(run: (action: Action) => unknown) {
    const action = state().action;
    return action ? run(action) : undefined;
  }

  const cast = {
    toggleMode: (n: number) => withAction((a) => announce(actions.toggleMode(a, n))),
    setX: (n: number | null) => withAction((a) => announce(actions.setX(a, n))),
    chooseColor: (color: string) => withAction((a) => change(actions.chooseColor(a, color))),
    chooseAltCost: (index: number) => withAction((a) => change(actions.chooseAltCost(a, index))),
    setOptionalCost: (name: string, times: number) =>
      withAction((a) => change(actions.setOptionalCost(a, name, times))),
    togglePitch: (id: string) => withAction((a) => change(actions.togglePitch(a, id))),
    toggleConvoke: (id: string) => withAction((a) => change(actions.toggleConvoke(a, id))),
    toggleDelve: (id: string) => withAction((a) => change(actions.toggleDelve(a, id))),
    toggleImprovise: (id: string) => withAction((a) => change(actions.toggleImprovise(a, id))),
    unfill: (slot: number, id: string) =>
      withAction((a) =>
        change({
          ...a,
          slots: a.slots.map((s, i) => (i === slot ? { ...s, targets: s.targets.filter((t) => t !== id) } : s)),
        }),
      ),
    /** Nothing is sent: the cast waits for the targets again. */
    resetTargets: () =>
      withAction((a) =>
        set({ action: { ...a, slots: a.slots.map((s) => ({ ...s, targets: [] })), freeTargets: [], shares: {} }, preview: null }),
      ),
    focusSlot: (slot: number) =>
      withAction((a) => set({ action: { ...a, focusSlot: a.focusSlot === slot ? null : slot } })),
    setShare: (id: string, n: number) => withAction((a) => set({ action: actions.setShare(a, id, n) })),
    payInstead: (group: number) => withAction((a) => change(costs.payInstead(a, group))),
    focusCost: (i: number) => withAction((a) => set({ action: { ...a, costFocus: a.costFocus === i ? null : i } })),
    holdPriority: (hold: boolean) => withAction((a) => set({ action: { ...a, holdPriority: hold } })),
    done: () => withAction((a) => (set({ action: actions.markDone(a) }), fire())),
    /** Another half or face of the card being cast. */
    chooseFace: (spellFace: string | null) =>
      withAction((a) => beginCast(a.card, { spellFace, fromZone: a.fromZone })),
    fire,
  };

  function cancel() {
    tapped = { id: "", at: 0 };
    closeMenu();
    castNumber += 1;
    set({ action: null, preview: null, ask: null, concedeArmed: false });
  }

  // ---- mana pins ---------------------------------------------------------

  /** Asks which ability and which colour, then calls `pin`. */
  function choosePin(card: Card, plan: PinPlan, pin: (color: string | null, index: number | null) => unknown): unknown {
    if (plan.kind === "ability") {
      return openMenu(card, menus.manaAbilityMenuItems(plan.abilities), (key) =>
        choosePin(card, planPinnedAbility(card, Number(key.slice("ability:".length))), pin),
      );
    }
    if (plan.kind === "colour") {
      return openMenu(card, menus.manaMenuItems(plan.colors), (key) =>
        pin(key.slice("colour:".length), plan.abilityIndex),
      );
    }
    if (plan.kind === "pin") return pin(plan.color, plan.abilityIndex);
  }

  function pinForCast(card: Card) {
    const action = state().action!;
    const plan = planPin(card, action.pinned);
    if (plan.kind === "unpin") return change(actions.unpinSource(action, card.id!));
    return choosePin(card, plan, (color, index) =>
      withAction((a) => change(actions.pinSource(a, card.id!, color, index))),
    );
  }

  function pinForQuestion(card: Card) {
    const pins = () => (state().decisionDraft.pinned as Action["pinned"] | undefined) || [];
    const plan = planPin(card, pins());
    if (plan.kind === "unpin") return setDraft({ pinned: pins().filter((p) => p.card_id !== card.id) });
    return choosePin(card, plan, (color, index) =>
      setDraft({ pinned: actions.pinSource({ pinned: pins() }, card.id!, color, index).pinned }),
    );
  }

  // ---- other actions -----------------------------------------------------

  function playLand(cardId: string) {
    return act("actions/play-land", { player: you(), card_id: cardId });
  }

  function cyclingOffer(card: Card | undefined, index: number): Cycler | undefined {
    const offers = (card?.special_actions as { cycling?: Cycler[] | null } | null | undefined)?.cycling;
    return offers?.find((offer) => offer.index === index);
  }

  /** A cycling cost's sacrifice, in the shape every other mandatory cost has. */
  function cyclingCosts(cardId: string, index: number): Affordance {
    const offer = cyclingOffer(findCard(cardId)?.card, index);
    const count = offer?.sacrifice?.count ?? 1;
    return {
      targets_anything: false,
      understood: true,
      requirements: [],
      candidates: [],
      mandatory_costs: [
        {
          kind: "sacrifice",
          key: "sacrificing",
          description: offer?.cost ?? "sacrifice",
          minimum: count,
          maximum: count,
          count_is_x: false,
          candidates: (offer?.sacrifice?.candidates ?? []).map((c) => ({ ...c, pays: "sacrifice" })),
        },
      ],
    } as unknown as Affordance;
  }

  function cycle(card: Card, index: number) {
    if (!cyclingOffer(card, index)?.sacrifice) {
      return keepingPriority(() => act("actions/cycle", { player: you(), card_id: card.id, ability_index: index }));
    }
    begin("cycle", card, { abilityIndex: index });
    return readAffordance();
  }

  /** Foretell, plot, suspend. An X (suspend) is asked for first. */
  function special(cardId: string, name: string, x?: number) {
    const card = findCard(cardId)?.card;
    const offer = ((card?.special_actions as Record<string, { x_minimum?: number } | undefined>) || {})[name];
    if (offer?.x_minimum !== undefined && offer.x_minimum !== null && x === undefined) {
      if (rules.running()) void rules.stop();
      return set({ ask: { cardId, keyword: name, name: card!.name ?? "", minimum: offer.x_minimum } });
    }
    set({ ask: null });
    return act(`actions/${name}`, { player: you(), card_id: cardId, ...(x === undefined ? {} : { x_value: x }) });
  }

  /** A keyword activation of a permanent: equip, level up, reconfigure, unlock. */
  function keyword(route: string, fields: Record<string, unknown>, expectedSeq?: number) {
    closeMenu();
    const body = { player: you(), ...fields, ...(expectedSeq === undefined ? {} : { expected_seq: expectedSeq }) };
    const go = () => act(`actions/${route}`, body);
    // the server passes after none of the other keywords
    return route === "unlock-door" ? go() : keepingPriority(go);
  }

  // ---- combat ------------------------------------------------------------

  function toggleAttacker(card: Card) {
    const id = card.id!;
    const draft = state().combatDraft;
    const defenders = combat.defenders(board()!);
    if (!draft[id] && !combat.attackCandidates(board()!).some((c) => c.id === id)) {
      return notify(`${card.name} cannot attack now`);
    }
    if (defenders.length <= 1 || draft[id]) {
      return set({ combatDraft: combat.toggleAttacker(draft, id, draft[id] || defenders[0].id) });
    }
    return openMenu(card, menus.defenderMenuItems(defenders), (key) =>
      set({ combatDraft: combat.toggleAttacker(state().combatDraft, id, key.slice("defender:".length)) }),
    );
  }

  function toggleBlock(card: Card) {
    const { pendingBlocker, combatDraft } = state();
    if (card.controller === control.actingAs(board()!)) return set({ pendingBlocker: card.id! });
    if (pendingBlocker) {
      set({ combatDraft: combat.toggleBlock(combatDraft, pendingBlocker, card.id!), pendingBlocker: null });
    }
  }

  function declare(route: string, body: Record<string, unknown>) {
    return act(route, body, async (res) => {
      if (!refused(res)) set({ combatDraft: {}, pendingBlocker: null });
      await settled(res);
    });
  }

  const attack = (draft: CombatDraft = state().combatDraft) =>
    declare("actions/attack", combat.attackBody(draft));
  const block = (draft: CombatDraft = state().combatDraft) =>
    declare("actions/declare-blockers", combat.blockBody(draft, you()));
  const attackAll = () => set({ combatDraft: combat.attackAll(board()!) });

  // ---- questions ---------------------------------------------------------

  /** Folds the open question away, or brings it back. */
  function fold(folded: boolean) {
    set({ folded });
  }

  /** This seat's own deck as dealt and what is still unseen of it. */
  function contents() {
    const path = `${config.apiBase()}/games/${gameId}?include=contents,decklist`;
    return http.api<Board>("GET", withSeat(path));
  }

  function setDraft(patch: DecisionDraft) {
    set({ decisionDraft: { ...state().decisionDraft, ...patch } });
  }

  /** The view model of this seat's question, or null. Combat declarations are
   * answered on the board (`attack`, `block`). */
  function asked(): ViewModel | null {
    const pending = question();
    if (!mine(pending) || pending.kind.startsWith("declare_")) return null;
    return decisions.viewModel(pending, state().decisionDraft);
  }

  /** Answers the standing question: with `answer`, else with what the draft
   * says. The answer names the question it was given for. */
  function decide(answer?: Record<string, unknown>) {
    const pending = question();
    const view = asked();
    const chosen = answer ?? (view?.submit?.enabled ? view.submit.answer : null);
    if (unseen() || !mine(pending) || !chosen) return;
    const body = { player: you(), generation: pending.generation ?? undefined, ...chosen };
    return act("decide", body, async (res) => {
      set({ decisionDraft: {} });
      await settled(res);
    });
  }

  const pregame = {
    mulligan: (take: boolean, bottom?: string[]) => {
      if (unseen()) return;
      // A new hand: the cards picked for the bottom are gone.
      if (take) setDraft({ bottom: [] });
      return act("pregame/mulligan", { player: you(), take, ...(bottom?.length ? { bottom } : {}) });
    },
    openingHandAction: (cardId: string) =>
      unseen() ? undefined : act("pregame/opening-hand/action", { player: you(), card_id: cardId }),
    openingHandFinish: () => (unseen() ? undefined : act("pregame/opening-hand/finish", { player: you() })),
  };

  /** Declarations that cannot be anything but "none" (or an attack the player
   * asked not to be asked about), and questions with one legal answer. */
  async function autoAnswer() {
    const b = board();
    const pending = question();
    // Not before the server said whether it answers, and never while it does.
    if (!b || !uid || !mine(pending) || rules.ready?.() === false || rules.serverAnswers?.()) return;
    const generation = generationOf(pending);
    if (pending.kind === "declare_attackers" || pending.kind === "declare_blockers") {
      if (generation !== null && generation === autoCombat) return;
      const attacking = pending.kind === "declare_attackers";
      const possible = attacking ? combat.attackCandidates(b).length : combat.blockCandidates(b).length;
      if (possible && (!attacking || rules.stops().askAttackers)) return;
      autoCombat = generation;
      await (attacking ? attack({}) : block({}));
      notify(attacking ? "no attack (auto)" : "no blocks (auto)");
    } else if (generation !== null && generation !== autoForced) {
      autoForced = generation;
      await send("POST", gamePath("decide-forced"), { player: you(), generation }, async (res) => {
        if (!res.auto_answered) return;
        notify(`auto: ${res.auto_answered.why}`);
        set({ decisionDraft: {} });
        await settled(res);
      });
    }
  }

  // ---- undo --------------------------------------------------------------

  /** What this seat can take back now. */
  const undoable = () => Object.values(state().board?.undo ?? {})[0] ?? null;

  function undo(cardId?: string) {
    const entry = undoable();
    if (!entry?.permanents.length) return;
    return act("actions/undo", { player: entry.player, ...(cardId ? { card_id: cardId } : {}) });
  }

  function cancelCast() {
    const entry = undoable();
    if (!entry?.cancel) return;
    set({ decisionDraft: {} });
    return act("actions/cancel-cast", { player: entry.player });
  }

  /** Esc: the innermost thing that is open. */
  function escape() {
    if (state().menu) return closeMenu();
    if (state().ask) return set({ ask: null });
    if (state().action) return cancel();
    if (undoable()?.cancel) return cancelCast();
    set({ combatDraft: {}, pendingBlocker: null, concedeArmed: false });
  }

  /** A land tapped for its first mana, with no menu. */
  function tapMana(id: string) {
    const card = state().board?.battlefield.find((c) => c.id === id);
    const first = card && mana.manaAbilities(card)[0];
    if (!card || !first || unreadLimit(first) || card.tapped || state().action || question()) return tapCard(id, { direct: true });
    if (doubled(id)) return;
    return beginActivate(card, first.index, mana.colorChoices(card, first.index)[0] ?? "");
  }

  // ---- priority ----------------------------------------------------------

  /** One priority, given up, on the board it was pressed on: refused as stale,
   * it is sent once more only when the board is unchanged. */
  function pass(again = false): Promise<unknown> | undefined {
    const b = board();
    // A pass while a cast is announced moves the game on under it.
    if (!b || state().action || !priority.passButtonsFor(b).includes("pass")) return;
    const seen = JSON.stringify(state().board);
    return act("actions/pass-priority", { player: you(), ...expected() }, async (res) => {
      if ((res as Outcome & { stale?: boolean }).stale) {
        await refresh();
        if (!again && JSON.stringify(state().board) === seen) return pass(true);
        return notify("the board moved, nothing was passed");
      }
      if (!res.paused) return settled(res);
      notePause(res);
      await refresh();
    });
  }

  const expected = () => (shownSeq === undefined ? {} : { expected_seq: shownSeq });

  function advance() {
    return act("advance", { player: you(), ...expected() });
  }

  function main() {
    const b = board();
    return b ? mainAction(b, state(), rules.running() !== null, asked(), rules.nextStop?.(b)) : null;
  }

  /** A folded question comes back; the press that finds it does not answer it. */
  const foldedAway = () => state().folded && Boolean(mine(question()) || state().board?.pregame);

  function pressMain() {
    if (foldedAway()) return fold(false);
    const button = main();
    if (!button || button.disabled) return;
    // the board shown may be older than what was just sent
    if (button.run !== "stop" && (unseen() || Date.now() < calmUntil || blocked())) return;
    const you_ = you();
    switch (button.run) {
      case "stop":
        return Date.now() < stopFrom ? undefined : rules.stop();
      case "onward":
        stopFrom = Date.now() + DOUBLE_CLICK_MS;
        return passing.passUntil("something");
      case "keep":
        return pregame.mulligan(false, (state().decisionDraft.bottom as string[] | undefined) ?? []);
      case "opening":
        return pregame.openingHandFinish();
      case "attack":
        return attack();
      case "block":
        return block();
      case "decide":
        return decide(button.answer);
      case "fire":
        return cast.done();
      case "advance":
        return advance();
      case "pass":
        return you_ ? pass() : undefined;
    }
  }

  async function ran(result: Promise<{ ok: boolean; reason?: string }>) {
    const answer = await result;
    if (!answer.ok) notify(answer.reason);
  }

  const passing = {
    passUntil: (until: PassUntil) => ran(rules.passUntil(until)),
    passThisTurn: () => ran(rules.passThisTurn()),
    cancelAll: () => rules.cancelAll(),
    stackTriggers: () => ran(rules.stackTriggers()),
    async skipStops() {
      await rules.skipStops();
      notify("stops are skipped while there is nothing to do");
    },
    keepPriority: () => rules.stops().keepPriorityByDefault,
    setKeepPriority: (on: boolean) => rules.setFlag("keepPriorityByDefault", on),
  };

  /** Yes or no to the question standing. */
  function answer(yes: boolean) {
    // a question can stand above a cast, so only these two refuse it
    if (blocked()) return;
    if (foldedAway()) return fold(false);
    const view = asked();
    if (!view) return;
    if (yes) return decide();
    if (view.secondary) return decide(view.secondary.answer);
  }

  let armedAt = 0;
  let armedFor: ReturnType<typeof setTimeout> | undefined;

  function disarmConcede() {
    clearTimeout(armedFor);
    if (state().concedeArmed) set({ concedeArmed: false });
  }

  /** Two calls: the first arms, the second concedes. "Confirm" appears under
   * the finger, so a second press at once is the same press. */
  function concede() {
    if (priority.concedeIntent(state().concedeArmed) === "arm") {
      armedAt = Date.now();
      clearTimeout(armedFor);
      armedFor = setTimeout(disarmConcede, 5000);
      return set({ concedeArmed: true });
    }
    if (Date.now() - armedAt < 600) return;
    return act("actions/concede", { player: you() });
  }

  const approving = new Set<number>();
  /** Recorded as approved, then played as this seat's own move; a record the
   * server did not take plays nothing. */
  async function approveAdvice(proposal: Advice) {
    if (!proposal.method || !proposal.path || approving.has(proposal.seq)) return;
    approving.add(proposal.seq);
    try {
      const recorded = await send("POST", gamePath(`advice/${proposal.seq}/approve`), { player: you() });
      if (!recorded || recorded.allowed === false) return notify(recorded?.reason);
      await send(proposal.method, adviceModel.withoutUid(proposal.path), proposal.body as Record<string, unknown>, settled);
    } finally {
      approving.delete(proposal.seq);
    }
  }

  function passForAiSeat(player: string) {
    if (!aiUid) return;
    return send("POST", http.withUid(gamePath("actions/pass-priority"), aiUid), { player, ...expected() }, settled);
  }

  function report(text: string) {
    return act("report", { player: you(), text });
  }

  return {
    gameId,
    uid,
    aiUid,
    rules,
    getState: store.get,
    subscribe: store.subscribe,
    /** The passing is read first, so that the first board has its ledger position. */
    start() {
      if (!rules.read) return source.start();
      // a read that hangs must not leave the page empty
      const late = new Promise<void>((done) => setTimeout(done, FIRST_READ_MS));
      void Promise.race([rules.read(), late]).then(() => stopped || source.start());
    },
    /** For good: nothing is read, sent or published afterwards. */
    stop() {
      stopped = true;
      clearTimeout(armedFor);
      dropRules();
      source.stop();
    },
    refresh,
    board,
    question,
    asked,
    tapCard,
    tapTarget,
    choose,
    closeMenu,
    cancel,
    cast,
    playLand,
    special,
    attack,
    block,
    attackAll,
    setDraft,
    fold,
    contents,
    pickForQuestion,
    decide,
    unseen,
    pregame,
    pass: () => (held() ? undefined : pass()),
    /** The page says when a window of its own is open. */
    windows: (open: () => boolean) => void (covered = open),
    covered: () => covered(),
    notify,
    advance,
    main,
    pressMain,
    passing,
    answer,
    undo,
    undoable,
    cancelCast,
    escape,
    tapMana,
    concede,
    disarmConcede,
    approveAdvice,
    passForAiSeat,
    report,
  };
}

export type Controller = ReturnType<typeof createController>;
