import type { Rect } from "../board/layout";

export type Tail = "up" | "down" | "left" | "right";
export type Placement = { x: number; y: number; tail: Tail; at: number };

const overlap = (a: Rect, b: Rect) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

/** Where the bubble goes: beside its card, inside `bounds`, over as little of
 * `keep` (the cards it speaks about and the main button) as can be. */
export function placeBubble(anchor: Rect, keep: Rect[], size: { w: number; h: number }, bounds: Rect, gap = 12): Placement {
  const { w, h } = size;
  const cx = anchor.x + anchor.w / 2;
  const cy = anchor.y + anchor.h / 2;
  const inX = (x: number) => clamp(x, bounds.x, bounds.x + bounds.w - w);
  const inY = (y: number) => clamp(y, bounds.y, bounds.y + bounds.h - h);
  const sides: [Tail, number, number][] = [
    ["down", inX(cx - w / 2), inY(anchor.y - h - gap)],
    ["up", inX(cx - w / 2), inY(anchor.y + anchor.h + gap)],
    ["right", inX(anchor.x - w - gap), inY(cy - h / 2)],
    ["left", inX(anchor.x + anchor.w + gap), inY(cy - h / 2)],
  ];
  // then anywhere in the box, the nearest to the card
  const steps = [0, 0.25, 0.5, 0.75, 1];
  const rest: [Tail, number, number][] = steps.flatMap((i) =>
    steps.map((j): [Tail, number, number] => {
      const x = inX(bounds.x + (bounds.w - w) * i);
      const y = inY(bounds.y + (bounds.h - h) * j);
      return [y + h <= cy ? "down" : "up", x, y];
    }),
  );
  let best: (Placement & { cost: number }) | null = null;
  for (const [index, [tail, x, y]] of [...sides, ...rest].entries()) {
    const box = { x, y, w, h };
    const covered = [anchor, ...keep].reduce((sum, r) => sum + overlap(box, r), 0);
    const away = Math.hypot(x + w / 2 - cx, y + h / 2 - cy);
    const cost = covered * 1000 + away + (index < sides.length ? 0 : bounds.w + bounds.h);
    const at = tail === "up" || tail === "down" ? clamp(cx - x, 14, w - 14) : clamp(cy - y, 14, h - 14);
    if (!best || cost < best.cost) best = { x: Math.round(x), y: Math.round(y), tail, at: Math.round(at), cost };
  }
  const { x, y, tail, at } = best!;
  return { x, y, tail, at };
}
