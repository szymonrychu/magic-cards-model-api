/** Vibration, where a browser can do it: Android Chromium. An iPhone has no
 * such call, Firefox answers it and does nothing, a desktop has no motor. */
import type { Board } from "../api/types";
import { control } from "../logic/control";

export function canVibrate(agent: string = globalThis.navigator?.userAgent ?? ""): boolean {
  return typeof globalThis.navigator?.vibrate === "function" && /Android/i.test(agent) && !/Firefox/i.test(agent);
}

export const BUZZ = { move: [40], attacked: [60, 60, 60], refused: [120] };

export type Cue = "move" | "attacked" | null;

/** What this board newly asks of the seat, as a key and a kind. */
export function cueOf(board: Board): { key: string; cue: Cue } {
  const pending = board.pending_decision;
  if (board.winner || board.drawn || board.pregame) return { key: "", cue: null };
  if (pending && control.decisionIsMine(board, pending)) {
    return { key: `ask ${pending.generation}`, cue: pending.kind === "declare_blockers" ? "attacked" : "move" };
  }
  if (!pending && control.holdsPriority(board)) return { key: `turn ${board.turn_number} ${board.step} ${board.stack.length}`, cue: "move" };
  return { key: "", cue: null };
}

export function buzz(pattern: number[]) {
  if (canVibrate()) navigator.vibrate(pattern);
}
