/** Who decides for whom this turn, for the turn label. */
import type { Board } from "../api/types";

export function controlNote(board: Board): { long: string; short: string } | undefined {
  const you = board.you;
  if (!you) return;
  const control = (board.player_control ?? {}) as Record<string, string>;
  const deciding = control[you];
  if (deciding && deciding !== you) return { long: `${deciding} decides for you`, short: "They decide" };
  const mine = Object.keys(control).filter((player) => control[player] === you && player !== you);
  if (mine.length) return { long: `You decide for ${mine.join(", ")}`, short: "You decide" };
}
