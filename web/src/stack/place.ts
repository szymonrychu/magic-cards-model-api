/** Where the stack panel lies. On a floating slot it takes the side, or a lower
 * place, where it covers no card a stack object or a fight is about; beside an
 * open question it takes what is free. When no place takes it whole it shrinks:
 * full, then short (name, owner, targets), then its head with the number. */

export type PanelForm = "full" | "short" | "head";

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** The least height at which each form is still of use. */
const LEAST: Record<PanelForm, number> = { full: 190, short: 110, head: 0 };

export interface Room {
  /** Left edges to try, the best first. */
  xs: number[];
  width: number;
  top: number;
  bottom: number;
  /** What must stay uncovered. */
  clear: Rect[];
}

export interface Spot {
  x: number;
  y: number;
  height: number;
}

/** The height free below (x, y) before something that must stay uncovered. */
function freeAt(room: Room, x: number, y: number): number {
  let limit = room.bottom;
  for (const r of room.clear) {
    if (r.right <= x || r.left >= x + room.width || r.bottom <= y) continue;
    if (r.top <= y) return 0;
    limit = Math.min(limit, r.top);
  }
  return limit - y;
}

/** The first place that takes `natural` height whole, else the first with `least`. */
function find(room: Room, natural: number, least: number): Spot | null {
  let second: Spot | null = null;
  for (const x of room.xs) {
    for (let y = room.top; y < room.bottom; y += 4) {
      const height = freeAt(room, x, y);
      if (height >= natural) return { x, y, height };
      if (!second && least < natural && height >= least) second = { x, y, height };
    }
  }
  return second;
}

export function choosePlace(room: Room, forms: { form: PanelForm; natural: number }[]): Spot & { form: PanelForm } {
  for (const { form, natural } of forms) {
    const spot = find(room, natural, Math.min(natural, LEAST[form] || natural));
    if (spot) return { ...spot, form };
  }
  const { form, natural } = forms[forms.length - 1];
  return { form, x: room.xs[0], y: room.top, height: natural };
}
