import type { Board } from "../api/types";
import { priority, type StopFlag, type Stops } from "../logic/priority";

export type PassUntil = "something" | "end_of_turn" | "my_turn" | "stack_empty" | "step" | "yield_turn";

/** `stale`: refused because the game had moved past the board it was asked on. */
export type Answer = { ok: boolean; reason?: string; stale?: boolean };

/** The board on the screen: its ledger position, and whether a new read shows the same. */
export type Shown = { seq: number | undefined; unchanged(): Promise<boolean> };

/** Passing, stops and yields. The server runs them (`passing/server.ts`); the
 * browser never passes on its own. */
export type PassRules = {
  stops(): Stops;
  running(): PassUntil | null;
  passUntil(until: PassUntil): Promise<Answer>;
  /** Until something happens, this turn only. */
  passThisTurn(): Promise<Answer>;
  stop(): Promise<void>;
  /** Every run, yield and automatic answer. */
  cancelAll(): Promise<void>;
  stackTriggers(): Promise<Answer>;
  skipStops(): Promise<unknown>;
  setFlag(flag: StopFlag, on: boolean): void;
  subscribe(listener: () => void): () => void;
  /** Reads the seat's passing from the server. */
  read?(): Promise<void>;
  /** The ledger position last read, for `expected_seq` of a pass. */
  seq?(): number | undefined;
  ready?(): boolean;
  /** The server gives the automatic answers; the page must not. */
  serverAnswers?(): boolean;
  /** Keep priority, or not, for the next cast or activation only. */
  keepNext?(keep: boolean): Promise<Answer>;
  /** What no run may start over, the board it is asked on, and where a refusal is said. */
  attach?(page: { held(): string | null; say(text: string): void; shown(): Shown }): void;
  /** The label of a run "until something happens" from this board. */
  nextStop?(board: Board): string;
};

const NOT_RUNNING: Answer = { ok: false, reason: "passing needs the server" };

/** A game without a server that passes: the settings stay on the page and
 * nothing runs. */
export function localRules(storage: Storage | null): PassRules {
  let stops = priority.loadStops(storage);
  const listeners = new Set<() => void>();
  return {
    stops: () => stops,
    running: () => null,
    passUntil: async () => NOT_RUNNING,
    passThisTurn: async () => NOT_RUNNING,
    stop: async () => {},
    cancelAll: async () => {},
    stackTriggers: async () => NOT_RUNNING,
    skipStops: async () => {},
    setFlag(flag, on) {
      stops = { ...stops, [flag]: on };
      for (const listener of listeners) listener();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
