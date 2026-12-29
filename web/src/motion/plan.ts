/** What moved between two pictures of the board. Pure; the events only say
 * where a card nobody saw came from or went to. */
import type { Board } from "../api/types";
import type { GameEvent } from "../events/stream";

export type PileName = "library" | "hand" | "graveyard" | "exile";
export type Pile = { pile: PileName; player: string };

/** Where a drawn card is: its centre, its upright size, and whether it is turned. */
export interface Spot {
  x: number;
  y: number;
  w: number;
  h: number;
  turned: boolean;
  zone: string;
}

export type Move =
  | { kind: "fly"; id: string; from: Spot | Pile; to: Spot | Pile; theirs: boolean }
  | { kind: "shift"; id: string; from: Spot; to: Spot; theirs: boolean }
  | { kind: "appear" | "fade"; id: string; theirs: boolean };

interface Where {
  zone: string;
  owner: string;
}

/** Every card a board names, and where. */
export function locations(board: Board): Map<string, Where> {
  const out = new Map<string, Where>();
  const add = (cards: readonly { id?: string | null; owner?: string | null; controller?: string | null }[], zone: string, holder?: string) => {
    for (const card of cards) if (card.id) out.set(card.id, { zone, owner: card.owner ?? card.controller ?? holder ?? "" });
  };
  add(board.battlefield, "battlefield");
  add(board.phased_out ?? [], "battlefield");
  add(board.stack, "stack");
  add(board.exile, "exile");
  for (const [player, cards] of Object.entries(board.graveyards)) add(cards, "graveyard", player);
  for (const [player, cards] of Object.entries(board.hands)) add(cards, "hand", player);
  // the cards of their hand we know are drawn there
  add(board.known_cards?.[board.you ?? ""]?.hand ?? [], "hand");
  return out;
}

type Ref = { id?: string };
type Place = { zone: string; player: string | null };
const PILES = new Set<string>(["library", "hand", "graveyard", "exile"]);

export function planMotion(prev: Map<string, Spot>, next: Map<string, Spot>, was: Map<string, Where>, now: Map<string, Where>, events: GameEvent[], you: string): Move[] {
  const moved = new Map<string, GameEvent>();
  for (const event of events) {
    const id = (event.card as Ref | undefined)?.id;
    if (id && (event.type === "move" || event.type === "created" || event.type === "ceased")) moved.set(id, event);
  }
  const moves: Move[] = [];
  for (const id of new Set([...prev.keys(), ...next.keys()])) {
    const before = prev.get(id);
    const after = next.get(id);
    const owner = now.get(id)?.owner ?? was.get(id)?.owner ?? "";
    const theirs = owner !== "" && owner !== you;
    const event = moved.get(id);
    if (before && after) {
      if (before.zone !== after.zone) moves.push({ kind: "fly", id, from: before, to: after, theirs });
      else if (before.turned !== after.turned || Math.abs(before.x - after.x) > 2 || Math.abs(before.y - after.y) > 2 || Math.abs(before.w - after.w) > 2) {
        moves.push({ kind: "shift", id, from: before, to: after, theirs });
      }
    } else if (after) {
      const old = was.get(id);
      // where it was before and only drawn now: it left a pile or an unfolded stack
      if (old && old.zone === now.get(id)?.zone) continue;
      if (event?.type === "created") {
        moves.push({ kind: "appear", id, theirs });
        continue;
      }
      const from = (event?.from as Place | undefined)?.zone ?? old?.zone ?? (theirs ? "hand" : "library");
      if (PILES.has(from)) moves.push({ kind: "fly", id, from: { pile: from as PileName, player: owner }, to: after, theirs });
      else moves.push({ kind: "appear", id, theirs });
    } else if (before) {
      const place = now.get(id);
      if (place && place.zone === was.get(id)?.zone) continue;
      const to = place?.zone ?? (event?.to as Place | undefined)?.zone;
      if (to && PILES.has(to)) moves.push({ kind: "fly", id, from: before, to: { pile: to as PileName, player: owner }, theirs });
      else moves.push({ kind: "fade", id, theirs });
    }
  }
  return moves;
}
