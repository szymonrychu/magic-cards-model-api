/** Cards playable from other zones, and what the player knows of the
 * opponent's hidden cards. */
import type { Board, Card } from "../api/types";

/** The board with the cards playable from elsewhere drawn after our hand. */
export function withOtherZones(board: Board): Board {
  const you = board.you;
  if (!you) return board;
  const hand = board.hands[you] ?? [];
  const extra = (board.play_permissions[you] ?? []).map((p) => p.card).filter((card) => !hand.some((c) => c.id === card.id));
  return extra.length ? { ...board, hands: { ...board.hands, [you]: [...hand, ...extra] } } : board;
}

export function knownOf(board: Board): { label: string; card: Card }[] {
  const you = board.you;
  const known = you ? board.known_cards?.[you] : undefined;
  if (!known) return [];
  const hand = known.hand.filter((card) => card.owner !== you).map((card) => ({ label: "In their hand", card }));
  const library = known.library.map((record) => ({
    label: `${record.card.owner === you ? "Your" : "Their"} library, ${record.index_from_top === 0 ? "top" : `${record.index_from_top + 1} from top`}`,
    card: record.card,
  }));
  return [...hand, ...library];
}
