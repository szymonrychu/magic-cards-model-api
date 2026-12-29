import type { Box } from "./place";

/** The side column of a lying board while no stack is in it: what lies between
 * the buttons above it and below it. Null when there is none. */
export function rail(view: { w: number; h: number }, lands: Box | undefined, buttons: Box[], stacked: boolean): Box | null {
  if (!lands || stacked || view.w <= view.h) return null;
  const x = lands.x + lands.w + 4;
  const w = view.w - x - 4;
  if (w < 150) return null;
  const inside = buttons.filter((b) => b.x + b.w > x + 4);
  const top = Math.max(4, ...inside.filter((b) => b.y < view.h / 3).map((b) => b.y + b.h + 4));
  const bottom = Math.min(view.h - 4, ...inside.filter((b) => b.y >= view.h / 3).map((b) => b.y - 4));
  return { x, y: top, w, h: bottom - top };
}
