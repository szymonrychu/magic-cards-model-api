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
    return controller.subscribe(() => {
      const board = controller.board();
      if (!board) return;
      const { key, cue } = cueOf(board);
      // nothing on the first board, which only shows where the game stands
      if (last !== null && key !== last && cue && settings.device().vibration) buzz(BUZZ[cue]);
      last = key;
    });
  }, [controller, settings]);
}
