/** Vibration, where a browser can do it: Android Chromium. An iPhone has no
 * such call, Firefox answers it and does nothing, a desktop has no motor. */
import type { Board } from "../api/types";
import { control } from "../logic/control";

export function canVibrate(agent: string = globalThis.navigator?.userAgent ?? ""): boolean {
  return typeof globalThis.navigator?.vibrate === "function" && /Android/i.test(agent) && !/Firefox/i.test(agent);
}

export const BUZZ = { move: [40], attacked: [60, 60, 60], refused: [120] };

export type Cue = "move" | "attacked" | null;

/** The attack on this seat or on its permanents, once per turn. */
function attackOf(board: Board): string {
  const attacks = (board.combat as { attacks?: { defender?: string }[] } | undefined)?.attacks ?? [];
  const mine = new Set([board.you, ...(board.battlefield ?? []).filter((c) => c.controller === board.you).map((c) => c.id)]);
  if (board.active_player === board.you || !attacks.some((a) => mine.has(a.defender))) return "";
  return `attack ${board.turn_number} ${board.active_player}`;
}

/** What this board newly asks of the seat, as a key and a kind, and the attack
 * on it, whether or not anything is asked. */
export function cueOf(board: Board): { key: string; cue: Cue; attack: string } {
  const pending = board.pending_decision;
  if (board.winner || board.drawn || board.pregame) return { key: "", cue: null, attack: "" };
  const attack = attackOf(board);
  if (pending && control.decisionIsMine(board, pending)) {
    return { key: `ask ${pending.generation}`, cue: pending.kind === "declare_blockers" ? "attacked" : "move", attack };
  }
  if (!pending && control.holdsPriority(board)) return { key: `turn ${board.turn_number} ${board.step} ${board.stack.length}`, cue: "move", attack };
  return { key: "", cue: null, attack };
}

export function buzz(pattern: number[]) {
  if (canVibrate()) navigator.vibrate(pattern);
}
