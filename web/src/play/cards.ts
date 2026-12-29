import type { Board, Card } from "../api/types";

/** A card the page can show, wherever it is. */
export function findCard(board: Board, id: string): Card | null {
  const stack = board.stack.filter((object) => object.kind === "spell") as unknown as Card[];
  const zones = [
    ...Object.values(board.hands),
    board.known_cards?.[board.you ?? ""]?.hand ?? [],
    board.battlefield,
    board.phased_out ?? [],
    stack,
    board.exile,
    board.command ?? [],
    ...Object.values(board.graveyards),
    Object.values(board.play_permissions).flat().map((p) => p.card),
  ];
  for (const cards of zones) {
    const card = cards.find((c) => c.id === id);
    if (card) return card;
  }
  return null;
}
