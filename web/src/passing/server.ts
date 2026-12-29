/** Passing on the server: the page reads the seat's passing with the board and
 * writes what the player changes. The server passes; the page never does so by
 * itself. */
import type { PassingSettings, PassingUpdate, PassingView, RunRequest } from "../api/schema.gen";
import type { StackEntry } from "../api/types";
import { config, http } from "../logic/api";
import { priority, type Stops } from "../logic/priority";
import type { Answer, PassRules, PassUntil } from "../game/rules";
import { keptPassing, type Settings, type Side } from "./settings";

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
  /** Bumped by every write, so that a read sent before it is dropped. */
  let writes = 0;
  let reading: Promise<void> | null = null;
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

  async function write(method: string, rest: string, body?: unknown): Promise<Answer> {
    if (!uid) return { ok: false, reason: "you are watching this game" };
    writes += 1;
    try {
      take(await http.api<PassingView>(method, url(rest), body));
      return { ok: true };
    } catch (error) {
      return { ok: false, reason: (error as Error).message };
    }
  }

  async function readOnce() {
    await settings.loaded;
    const at = writes;
    const next = await http.api<PassingView>("GET", url());
    if (at !== writes) return;
    take(next);
    if (opened) return;
    opened = true;
    // Once per page: the server keeps the settings by game, so the player's own
    // are sent to a game that holds others, and a new seat is put on the
    // server's passing.
    const own = settings.account().passing;
    const held = next.settings as unknown as Record<string, unknown>;
    const differs = Object.entries(own ?? {}).some(([key, value]) => stable(value) !== stable(held[key]));
    if (!next.active || differs) await write("PUT", "", own ?? {});
  }

  function read(): Promise<void> {
    if (!uid) return Promise.resolve();
    reading ??= readOnce()
      // the next board read asks again
      .catch(() => {})
      .finally(() => (reading = null));
    return reading;
  }

  /** A change of the game's settings; `keep` also makes it the account's. */
  async function update(patch: PassingUpdate, keep = false): Promise<Answer> {
    const before = current();
    if (view) {
      view = { ...view, settings: { ...view.settings, ...(patch as Partial<PassingSettings>) } };
      tell();
    }
    if (keep) settings.setAccount({ passing: { ...(settings.account().passing ?? keptPassing(before)), ...(patch as object) } });
    return write("PUT", "", patch);
  }

  function setSide(step: string, side: Side) {
    const stops = { ...current().stops };
    for (const name of twins(step)) {
      if (side === "off") delete stops[name];
      else stops[name] = side;
    }
    return update({ stops: stops as PassingUpdate["stops"] }, true);
  }

  const start = (body: RunRequest) => write("POST", "/run", body);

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
    running: () => (view?.run?.until as PassUntil | undefined) ?? null,
    passUntil: (until) => start({ until }),
    passThisTurn: () => start({ until: "something", this_turn: true }),
    stop: async () => void (await write("DELETE", "/run")),
    async cancelAll() {
      await write("DELETE", "/run");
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
    keepNext: async (keep) => void (await write("PUT", "", { keep_next: keep })),
  };

  return {
    ...rules,
    view: () => view,
    settings: current,
    update,
    setSide,
    side: (step: string): Side => (current().stops[step] as Side | undefined) ?? "off",
    cycle: (step: string) => setSide(step, priority.nextStopSide(boardStops(), step)),
    passUntilStep: (step: string) => start({ until: "step", step: step as RunRequest["step"], side: "both" }),
    stopBefore: (objectId: string) => update({ stop_before: objectId }),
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
