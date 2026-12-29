import type { Board, GameLog, Question } from "../api/types";
import type { Action } from "../logic/actions";
import type { CombatDraft } from "../logic/combat";
import type { DecisionDraft } from "../logic/decisions";
import type { MenuItem } from "../logic/menus";

export type Menu = { token: number; cardId: string; title: string; items: MenuItem[] };
/** A question a command of ours paused on, until a later board read shows it gone. */
export type Pause = { generation: number; pending: Question; readSeq: number };
export type Notice = { id: number; text: string };

export type State = {
  board: Board | null;
  log: GameLog;
  /** "idle" before the first read, "ok", "signed out", or "error: ...". */
  connection: string;
  /** Submissions of ours that are outstanding, their board read included. */
  busy: number;
  action: Action | null;
  preview: { tapped: unknown[] } | null;
  actionRows: { cardId: string; rows: unknown[] } | null;
  menu: Menu | null;
  decisionDraft: DecisionDraft;
  combatDraft: CombatDraft;
  /** The blocker picked, waiting for its attacker. */
  pendingBlocker: string | null;
  pause: Pause | null;
  concedeArmed: boolean;
  /** A special action that needs a number before it can be sent (suspend X). */
  ask: { cardId: string; keyword: string; name: string; minimum: number } | null;
  notices: Notice[];
  /** Card id to what it can do right now; arrives after the board. */
  playable: Record<string, string[]>;
  /** Battlefield card ids in the order last seen. */
  order: string[];
  /** The open question is folded away to show the board. */
  folded: boolean;
};

export const emptyState = (): State => ({
  board: null,
  log: { entries: [], lastSeq: 0 },
  connection: "idle",
  busy: 0,
  action: null,
  preview: null,
  actionRows: null,
  menu: null,
  decisionDraft: {},
  combatDraft: {},
  pendingBlocker: null,
  pause: null,
  concedeArmed: false,
  ask: null,
  notices: [],
  playable: {},
  order: [],
  folded: false,
});

export type Store = {
  get(): State;
  set(patch: Partial<State>): void;
  subscribe(listener: () => void): () => void;
};

export function createStore(initial: State): Store {
  let state = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => state,
    set(patch) {
      state = { ...state, ...patch };
      for (const listener of listeners) listener();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export type Ticket = { seq: number; mutations: number };

/** Orders board reads against each other and against our own requests: a read
 * that overlaps a request of ours, or that was issued before one already
 * published, is thrown away. */
export function createGate() {
  let mutations = 0;
  let issued = 0;
  let written = 0;
  return {
    mutate() {
      mutations += 1;
    },
    ticket: (): Ticket => ({ seq: (issued += 1), mutations }),
    current: (ticket: Ticket) => ticket.mutations === mutations,
    accept(ticket: Ticket) {
      if (ticket.mutations !== mutations || ticket.seq <= written) return false;
      written = ticket.seq;
      return true;
    },
    issued: () => issued,
  };
}

export type Gate = ReturnType<typeof createGate>;
