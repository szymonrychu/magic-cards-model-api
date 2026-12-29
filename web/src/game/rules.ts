import type { StackEntry } from "../api/types";
import { priority, type Side, type StopFlag, type Stops } from "../logic/priority";

export type PassUntil = "something" | "end_of_turn" | "my_next_turn" | "stack_empty";

/** Passing, stops and yields. The server runs them (task B4); this interface is
 * what that implementation replaces. The browser never passes on its own. */
export type PassRules = {
  stops(): Stops;
  running(): PassUntil | null;
  passUntil(until: PassUntil): Promise<{ ok: boolean; reason?: string }>;
  stop(): Promise<void>;
  stackTriggers(): Promise<{ ok: boolean; reason?: string }>;
  toggleStop(side: Side, step: string): void;
  setFlag(flag: StopFlag, on: boolean): void;
  toggleYield(object: StackEntry): void;
  /** The ledger position last read, for `expected_seq` of a pass. */
  seq?(): number | undefined;
  subscribe(listener: () => void): () => void;
};

/** Until the server runs them: the settings live in the browser, under the old
 * UI's key, and nothing runs. */
export function localRules(storage: Storage | null): PassRules {
  let stops = priority.loadStops(storage);
  const listeners = new Set<() => void>();
  const save = (next: Stops) => {
    stops = next;
    priority.saveStops(storage, stops);
    for (const listener of listeners) listener();
  };
  return {
    stops: () => stops,
    running: () => null,
    passUntil: async () => ({ ok: false, reason: "the server does not run pass until yet" }),
    stop: async () => {},
    stackTriggers: async () => ({ ok: false, reason: "the server does not stack triggers yet" }),
    toggleStop(side, step) {
      const list = stops[side];
      save({ ...stops, [side]: list.includes(step) ? list.filter((s) => s !== step) : [...list, step] });
    },
    setFlag: (flag, on) => save({ ...stops, [flag]: on }),
    toggleYield: (object) => save(priority.toggleYield(stops, object)),
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
