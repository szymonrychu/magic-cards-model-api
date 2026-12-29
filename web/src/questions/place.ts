/** Where the question goes. No page access: the caller measures. */
export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Seen {
  view: { w: number; h: number };
  /** The players' numbers, the main button and our own two rows. */
  panels: Box[];
  main?: Box;
  lands?: Box;
  hand?: Box;
  /** The row with the turn, the phase and the phase icons. */
  strip?: Box;
  stack?: Box;
  /** The cards do not fit beside the strip: the window may lie over it and
   * over our rows, on an upright phone over the whole board between the two
   * players' numbers. */
  grow?: boolean;
}

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
  Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/** The part of the screen a window may take: never the life totals, the counts
 * or the main button. On an upright phone it is our own lands and hand, until
 * it grows. */
export function room({ view, panels, main, lands, hand, strip, stack, grow }: Seen): Box {
  const upright = view.w < 500 && view.h > view.w;
  if (upright && !grow && lands && hand) {
    const y = strip ? strip.y + strip.h : lands.y;
    return { x: 0, y, w: view.w, h: hand.y + hand.h - y };
  }
  let [left, top, right, bottom] = [0, 0, view.w, view.h];
  for (const panel of panels) {
    const column = panel.h > panel.w * 0.7;
    if (column && panel.x + panel.w < view.w / 2) left = Math.max(left, panel.x + panel.w);
    else if (panel.y + panel.h < view.h / 2) top = Math.max(top, panel.y + panel.h);
    else bottom = Math.min(bottom, panel.y);
  }
  if (main && main.x >= left) {
    if (main.x > view.w * 0.6 && !upright) right = Math.min(right, main.x);
    else bottom = Math.min(bottom, main.y);
  }
  // the stack stays whole beside it where enough is left
  if (stack && stack.x > view.w / 2 && stack.x - left >= 360) right = Math.min(right, stack.x - 4);
  // a strip across the middle: the window lies on one side of it
  if (strip && !grow && strip.w > view.w * 0.35) {
    const above = strip.y - top;
    const below = bottom - (strip.y + strip.h);
    // over the opponent's side whenever that holds a window of cards
    if (above >= Math.min(below * 0.8, 280)) bottom = strip.y;
    else top = strip.y + strip.h;
  }
  return { x: left, y: top, w: right - left, h: bottom - top };
}

/** Where a bar of `size` goes inside `view`: over as little of `never` (life,
 * counts, turn and phase) as possible, then of `keep` (cards that can be
 * picked), then of `avoid`, then as near `anchor` as possible, else as low as
 * possible and in the middle. */
export function place(view: { w: number; h: number }, size: { w: number; h: number }, keep: Box[], avoid: Box[] = [], anchor?: Box, never: Box[] = []) {
  const gap = 6;
  const maxX = Math.max(gap, view.w - size.w - gap);
  const maxY = Math.max(gap, view.h - size.h - gap);
  const xs = [(view.w - size.w) / 2, gap, maxX].map((x) => Math.max(gap, Math.min(maxX, x)));
  const ys: number[] = [];
  for (let y = maxY; y > gap; y -= 8) ys.push(y);
  ys.push(gap);
  const target = anchor
    ? { x: anchor.x + anchor.w / 2, y: anchor.y + anchor.h / 2 }
    : { x: view.w / 2, y: view.h };
  let best = { x: xs[0], y: maxY };
  let score = [Infinity, Infinity, Infinity, Infinity];
  for (const y of ys) {
    for (const x of xs) {
      const under = (boxes: Box[]) => boxes.reduce((sum, box) => sum + overlap({ x, y, ...size }, box), 0);
      const far = Math.hypot(x + size.w / 2 - target.x, y + size.h / 2 - target.y);
      const next = [under(never), under(keep), under(avoid), far];
      const first = next.findIndex((n, i) => n !== score[i]);
      if (first >= 0 && next[first] < score[first]) {
        score = next;
        best = { x, y };
      }
    }
  }
  return { x: Math.round(best.x), y: Math.round(best.y) };
}
