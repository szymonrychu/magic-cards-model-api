/** Passing on the server: the page reads the seat's passing with the board and
 * writes what the player changes. The server passes; the page never does so by
 * itself. */
import type { PassingSettings, PassingUpdate, PassingView, RunRequest } from "../api/schema.gen";
import type { StackEntry } from "../api/types";
import { config, http } from "../logic/api";
import { priority, type Stops } from "../logic/priority";
import { onward } from "../game/onward";
import type { Answer, PassRules, PassUntil } from "../game/rules";
import { READ_MS } from "../game/source";
import { stopSet } from "./words";
import { keptPassing, type KeptPassing, type Settings, type Side } from "./settings";

export type AutoAnswer = PassingSettings["auto_answers"][number];

const DEFAULT: PassingSettings = {
  stops: { precombat_main: "mine", declare_attackers: "both", postcombat_main: "mine", end_step: "theirs" },
  on_stack: true,
  at_own_attack: true,
  ask_blockers: true,
  auto_pass_nothing: true,
  skip_idle_stops: false,
  auto_forced: true,
  keep_priority: true,
  order_identical_triggers: false,
  yields: [],
  auto_answers: [],
};

/** The strip has one icon for combat damage, the engine two steps. */
const twins = (step: string) => (step === "combat_damage" ? ["combat_damage", "first_strike_damage"] : [step]);

const sameYield = (a: Record<string, unknown>, b: StackEntry) =>
  a.controller === b.controller && a.name === b.name && (a.text ?? null) === (("text" in b ? b.text : null) ?? null);

/** The same value, whatever order its keys came in. */
const stable = (value: unknown): string =>
  JSON.stringify(value, (_, v: unknown) => (v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort()) : v));

export function createServerPassing(gameId: string, uid: string | null, settings: Settings) {
  let view: PassingView | null = null;
  /** Bumped by every write: only the newest one's answer is taken. */
  let writes = 0;
  /** Writes go one after another, so that the server ends with the newest. */
  let queue: Promise<unknown> = Promise.resolve();
  let page: Parameters<NonNullable<PassRules["attach"]>>[0] = {
    held: () => null,
    say: () => {},
    shown: () => ({ seq: undefined, unchanged: async () => false }),
  };
  let reading: Promise<void> | null = null;
  /** Runs asked for and not answered; `sent` is one the server already has. */
  let starting: { until: PassUntil; sent: Promise<Answer> | null }[] = [];
  let stops = 0;
  let opened = false;
  const listeners = new Set<() => void>();
  const tell = () => {
    for (const listener of listeners) listener();
  };
  const url = (rest = "") => http.withUid(`${config.apiBase()}/games/${gameId}/passing${rest}`, uid!);
  const current = () => view?.settings ?? { ...DEFAULT, ...settings.account().passing };

  function take(next: PassingView) {
    const changed = JSON.stringify(next) !== JSON.stringify(view);
    view = next;
    if (changed) tell();
  }

  /** A write that is not answered in time is given up. */
  async function send(method: string, rest: string, body: unknown, mine: number): Promise<Answer> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, fail) => (timer = setTimeout(() => fail(new Error("no answer")), READ_MS)));
    try {
      const next = await Promise.race([http.api<PassingView>(method, url(rest), body), late]);
      if (mine === writes) take(next);
      return { ok: true };
    } catch (error) {
      // what the page shows may never have arrived
      if (mine === writes) void read();
      const failed = error as Error & { body?: { stale?: boolean } };
      return { ok: false, reason: failed.message, stale: !!failed.body?.stale };
    } finally {
      clearTimeout(timer);
    }
  }

  function write(method: string, rest: string, body?: unknown): Promise<Answer> {
    if (!uid) return Promise.resolve({ ok: false, reason: "you are watching this game" });
    const mine = (writes += 1);
    // Stop does not wait behind a write that hangs.
    if (method === "DELETE") {
      const sent = send(method, rest, body, mine);
      queue = Promise.all([queue, sent]);
      return sent;
    }
    const sent = queue.then(() => send(method, rest, body, mine));
    queue = sent;
    return sent;
  }

  /** A change of a setting that was refused says so. */
  async function said(answer: Promise<Answer>, what = "Not changed") {
    const result = await answer;
    if (!result.ok) page.say(`${what}: ${result.reason}`);
    return result;
  }

  async function readOnce() {
    await settings.loaded;
    for (let last; last !== queue; ) await (last = queue);
    const at = writes;
    const next = await http.api<PassingView>("GET", url());
    if (at !== writes) return;
    take(next);
    if (opened) return;
    opened = true;
    // Once per page: the server keeps the settings by game, so the player's own
    // are sent to a game that holds others, and a new seat is put on the
    // server's passing.
    // Unread preferences are not the browser's: nothing of them is sent.
    const own = settings.unread() ? null : { ...settings.account().passing };
    const held = next.settings as unknown as Record<string, unknown>;
    // key 8 turned it on for this game
    if (held.skip_idle_stops) delete own?.auto_pass_nothing;
    const differs = Object.entries(own ?? {}).some(([key, value]) => stable(value) !== stable(held[key]));
    if (!next.active || differs) await write("PUT", "", own ?? {});
  }

  function read(): Promise<void> {
    if (!uid) return Promise.resolve();
    reading ??= Promise.race([readOnce(), new Promise<void>((done) => setTimeout(done, READ_MS))])
      // the next board read asks again
      .catch(() => {})
      .finally(() => (reading = null));
    return reading;
  }

  /** A change of the game's settings; `keep` also makes it the account's. */
  async function update(patch: PassingUpdate, keep = false): Promise<Answer> {
    const before = current();
    if (view) {
      let one_time_stops = view.one_time_stops;
      if (patch.stop_before) {
        one_time_stops = one_time_stops.filter((s) => s.object_id !== patch.stop_before);
        if (patch.stop_before_on) one_time_stops = [...one_time_stops, { object_id: patch.stop_before }];
      }
      view = { ...view, one_time_stops, settings: { ...view.settings, ...(patch as Partial<PassingSettings>) } };
      tell();
    }
    if (keep) settings.setPassing(patch as KeptPassing, keptPassing(before));
    return said(write("PUT", "", patch));
  }

  function setSide(step: string, side: Side) {
    const stops = { ...current().stops };
    for (const name of twins(step)) {
      if (side === "off") delete stops[name];
      else stops[name] = side;
    }
    return update({ stops: stops as PassingUpdate["stops"] }, true);
  }

  // every kind of run starts here
  const start = async (body: RunRequest): Promise<Answer> => {
    const at = stops;
    const shown = page.shown();
    const answer = await ask({ ...body, expected_seq: shown.seq });
    if (!answer.stale) return answer;
    // asked once more only when nothing on the board changed
    if (!(await shown.unchanged()) || at !== stops) return { ok: false, reason: "the board moved, nothing was passed" };
    return ask({ ...body, expected_seq: page.shown().seq });
  };

  const ask = (body: RunRequest): Promise<Answer> => {
    const held = page.held();
    if (held || !uid) return held ? Promise.resolve({ ok: false, reason: held }) : write("POST", "/run", body);
    const mine = { until: body.until as PassUntil, sent: null as Promise<Answer> | null };
    const at = stops;
    const before = queue;
    const mineWrite = (writes += 1);
    starting.push(mine);
    tell();
    const answer = before.then((): Promise<Answer> | Answer => {
      // Stop was pressed while it still waited its turn
      if (at !== stops) return { ok: true };
      return (mine.sent = send("POST", "/run", body, mineWrite));
    });
    queue = answer;
    return answer.finally(() => {
      starting = starting.filter((s) => s !== mine);
      tell();
    });
  };

  async function stop(): Promise<Answer> {
    stops += 1;
    const sent = starting.flatMap((s) => s.sent ?? []);
    let answer = write("DELETE", "/run");
    // a start still on its way may reach the server after the stop: one more goes
    // after it, and a run asked for from now on waits for that one
    if (uid && sent.length) {
      const mine = (writes += 1);
      answer = Promise.all([answer, ...sent]).then(() => send("DELETE", "/run", undefined, mine));
      queue = answer;
    }
    return said(answer, "Not stopped");
  }

  const boardStops = (): Stops => {
    const now = current();
    const side = (which: "mine" | "theirs") => Object.keys(now.stops).filter((s) => now.stops[s] === which || now.stops[s] === "both");
    return {
      mine: side("mine"),
      theirs: side("theirs"),
      onStack: now.on_stack,
      keepPriorityByDefault: now.keep_priority,
      oneClick: false,
      askAttackers: now.at_own_attack,
      askBlockers: now.ask_blockers,
      autoForced: now.auto_forced,
      autoPassNothing: now.auto_pass_nothing,
      tappedToast: true,
      yieldTo: now.yields,
    };
  };

  const rules: PassRules = {
    stops: boardStops,
    running: () => (view?.run?.until as PassUntil | undefined) ?? starting[0]?.until ?? null,
    passUntil: (until) => start({ until }),
    passThisTurn: () => start({ until: "something", this_turn: true }),
    stop: async () => void (await stop()),
    async cancelAll() {
      await stop();
      await update({ yields: [], auto_answers: [], order_identical_triggers: false, skip_idle_stops: false });
    },
    stackTriggers: () => update({ order_identical_triggers: true }),
    skipStops: () => update({ skip_idle_stops: true, auto_pass_nothing: true }),
    setFlag(flag, on) {
      const key = { onStack: "on_stack", keepPriorityByDefault: "keep_priority", askAttackers: "at_own_attack", autoPassNothing: "auto_pass_nothing" }[flag];
      void update({ [key]: on }, true);
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    read,
    seq: () => view?.seq,
    ready: () => !uid || view !== null,
    serverAnswers: () => !!view?.server_answers,
    keepNext: (keep) => write("PUT", "", { keep_next: keep }),
    attach: (to) => void (page = to),
    nextStop: (board) => {
      const now = current();
      return onward(board, { stops: now.stops, askAttackers: now.at_own_attack, once: view?.one_time_stops ?? [], skipIdle: now.skip_idle_stops });
    },
  };

  const side = (step: string): Side => {
    const sides = twins(step).map((name) => current().stops[name] as Side | undefined);
    const has = (which: Side) => sides.some((s) => s === which || s === "both");
    return has("mine") && has("theirs") ? "both" : has("mine") ? "mine" : has("theirs") ? "theirs" : "off";
  };

  return {
    ...rules,
    view: () => view,
    settings: current,
    update,
    setSide,
    side,
    /** The stop shown for combat damage is only the first strike step's. */
    firstStrikeOnly: () => !current().stops.combat_damage && !!current().stops.first_strike_damage,
    cycle(step: string) {
      const now = side(step);
      const lit = (which: Side) => (now === which || now === "both" ? [step] : []);
      const next = priority.nextStopSide({ ...boardStops(), mine: lit("mine"), theirs: lit("theirs") }, step);
      // a refusal says so after it
      page.say(stopSet(step, next));
      return setSide(step, next);
    },
    async passUntilStep(step: string) {
      const answer = await start({ until: "step", step: step as RunRequest["step"], side: "both" });
      if (!answer.ok) page.say(answer.reason!);
      return answer;
    },
    stopBefore: (objectId: string, on: boolean) => update({ stop_before: objectId, stop_before_on: on }),
    takeBackYield(entry: PassingSettings["yields"][number]) {
      const list = current().yields as NonNullable<PassingUpdate["yields"]>;
      const same = (y: (typeof list)[number]) => y.controller === entry.controller && y.name === entry.name && (y.text ?? null) === (entry.text ?? null);
      return update({ yields: list.filter((y) => !same(y)) });
    },
    yielded: (object: StackEntry) => current().yields.some((y) => sameYield(y, object)),
    toggleYield(object: StackEntry) {
      const list = current().yields as NonNullable<PassingUpdate["yields"]>;
      const text = "text" in object ? object.text : undefined;
      const without = list.filter((y) => !sameYield(y, object));
      return update({
        yields: without.length < list.length ? without : [...list, { controller: object.controller!, name: object.name!, text }],
      });
    },
    /** `answer` null forgets the stored one. */
    autoAnswer(entry: Omit<AutoAnswer, "answer">, answer: boolean | null) {
      const list = current().auto_answers as NonNullable<PassingUpdate["auto_answers"]>;
      const rest = list.filter((a) => a.name !== entry.name || (a.text ?? null) !== (entry.text ?? null) || a.prompt !== entry.prompt);
      return update({ auto_answers: answer === null ? rest : [...rest, { ...(entry as { name: string; prompt: string }), answer }] });
    },
  };
}

export type ServerPassing = ReturnType<typeof createServerPassing>;

export const serverOf = (rules: PassRules) => ("view" in rules ? (rules as ServerPassing) : null);
