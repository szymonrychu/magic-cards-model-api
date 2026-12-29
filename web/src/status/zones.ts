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

export type Seen = { username: string; zone: "hand" | "library"; label: string; card: Card };

/** What the player knows of hidden cards, by the zone it is in. */
export function knownOf(board: Board): Seen[] {
  const you = board.you;
  const known = you ? board.known_cards?.[you] : undefined;
  if (!known) return [];
  const hand: Seen[] = known.hand.filter((card) => card.owner !== you).map((card) => ({ username: card.owner!, zone: "hand", label: "In hand", card }));
  const library: Seen[] = known.library.map((record) => ({
    username: record.card.owner!,
    zone: "library",
    label: record.index_from_top === 0 ? "On top" : `${record.index_from_top + 1} from the top`,
    card: record.card,
  }));
  return [...hand, ...library];
}

export function seenZones(board: Board): Record<string, ("hand" | "library")[]> {
  const out: Record<string, ("hand" | "library")[]> = {};
  for (const { username, zone } of knownOf(board)) {
    out[username] ??= [];
    if (!out[username].includes(zone)) out[username].push(zone);
  }
  return out;
}
