import { useEffect, useSyncExternalStore } from "react";
import type { Controller } from "../game/controller";
import { BUZZ, buzz, cueOf } from "./haptics";
import { serverOf, type ServerPassing } from "./server";
import type { Settings } from "./settings";

/** The seat's passing and settings, drawn again when either changes. */
export function usePassing(controller: Controller, settings: Settings): ServerPassing | null {
  const passing = serverOf(controller.rules);
  useSyncExternalStore(settings.subscribe, settings.version);
  return passing;
}

/** A buzz when the seat gets the move or is attacked, when the setting is on. */
export function useHaptics(controller: Controller, settings: Settings) {
  useEffect(() => {
    let last: string | null = null;
    let attacked = "";
    return controller.subscribe(() => {
      const board = controller.board();
      if (!board) return;
      const { key, cue, attack } = cueOf(board);
      const news = attack !== "" && attack !== attacked;
      // the blockers question of an attack already buzzed is only a move
      const kind = news ? "attacked" : key !== last ? (cue === "attacked" && attack ? "move" : cue) : null;
      // nothing on the first board, which only shows where the game stands
      if (last !== null && kind && settings.device().vibration) buzz(BUZZ[kind]);
      last = key;
      attacked = attack || attacked;
    });
  }, [controller, settings]);
}
