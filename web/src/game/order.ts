import type { Board } from "../api/types";

/** Card ids in the order last seen. A permanent that phases out leaves the
 * engine's battlefield list, and keeps its place by this one. */
export function keepOrder(order: string[], board: Board): string[] {
  const now = [...board.battlefield, ...(board.phased_out ?? [])].map((card) => card.id!);
  const here = new Set(now);
  const kept = order.filter((id) => here.has(id));
  const known = new Set(kept);
  return [...kept, ...now.filter((id) => !known.has(id))];
}
