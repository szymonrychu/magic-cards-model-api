import type { Board } from "../api/types";

export type Result = { title: string; reason: string };

/** Who won and why, as far as the final board tells. */
export function resultOf(board: Board): Result {
  const you = board.you ?? "";
  const losers = board.players.filter((p) => (board.winner ? p.username !== board.winner : true));
  const title = board.drawn || !board.winner ? "Draw" : board.winner === you ? "You win" : "You lose";
  if (board.drawn) return { title, reason: "Neither player can win." };
  const reasons = losers.map((p) => {
    const who = p.username === you ? "You" : p.username;
    const have = p.username === you ? "have" : "has";
    if (board.conceded.includes(p.username)) return `${who} conceded.`;
    if (p.life <= 0) return `${who} ${have} no life left.`;
    if ((p.counters.poison ?? 0) >= 10) return `${who} ${have} ten poison counters.`;
    if (p.library_count === 0) return `${who} had to draw from an empty library.`;
    return `${who} lost the game to a card's effect.`;
  });
  return { title, reason: reasons.join(" ") };
}
