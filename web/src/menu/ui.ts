/** What of the log, the lists and the dialogs is open, per game page. Outside
 * the page's state so that the board and the controller know nothing of it. */
import { useSyncExternalStore } from "react";
import type { Controller } from "../game/controller";

export type Dialog = "report" | "notices" | "review" | "seen";
export interface Ui {
  log: boolean;
  dialog: Dialog | null;
  /** The zone whose seen cards are shown. */
  seen?: { username: string; zone: string };
  /** A card shown large by its name alone. */
  card: string | null;
  /** How many notices there were when the list was last open. */
  noticesSeen: number;
}

function create() {
  let state: Ui = { log: false, dialog: null, card: null, noticesSeen: 0 };
  const listeners = new Set<() => void>();
  return {
    get: () => state,
    set(patch: Partial<Ui>) {
      state = { ...state, ...patch };
      for (const listener of listeners) listener();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    /** Closes what lies on top; false when nothing was open. */
    close() {
      if (state.card) this.set({ card: null });
      else if (state.dialog) this.set({ dialog: null });
      else if (state.log) this.set({ log: false });
      else return false;
      return true;
    },
  };
}

const stores = new WeakMap<Controller, ReturnType<typeof create>>();

export function uiOf(controller: Controller) {
  let store = stores.get(controller);
  if (!store) stores.set(controller, (store = create()));
  return store;
}

export function useUi(controller: Controller): Ui {
  const store = uiOf(controller);
  return useSyncExternalStore(store.subscribe, store.get);
}
