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
}

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) *
  Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));

/** The part of the screen a window may take: never the life totals, the counts
 * or the main button. On an upright phone it is our own lands and hand. */
export function room({ view, panels, main, lands, hand }: Seen): Box {
  if (view.w < 500 && view.h > view.w && lands && hand) {
    return { x: 0, y: lands.y, w: view.w, h: hand.y + hand.h - lands.y };
  }
  let [left, top, right, bottom] = [0, 0, view.w, view.h];
  for (const panel of panels) {
    const column = panel.h > panel.w * 0.7;
    if (column && panel.x + panel.w < view.w / 2) left = Math.max(left, panel.x + panel.w);
    else if (panel.y + panel.h < view.h / 2) top = Math.max(top, panel.y + panel.h);
    else bottom = Math.min(bottom, panel.y);
  }
  if (main && main.x >= left) {
    if (main.x > view.w * 0.6) right = Math.min(right, main.x);
    else bottom = Math.min(bottom, main.y);
  }
  return { x: left, y: top, w: right - left, h: bottom - top };
}

/** Where a bar of `size` goes inside `view`: over as little of `keep` (cards
 * that can be picked) as possible, then of `avoid`, then as near `anchor` as
 * possible, else as low as possible and in the middle. */
export function place(view: { w: number; h: number }, size: { w: number; h: number }, keep: Box[], avoid: Box[] = [], anchor?: Box) {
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
  let score = Infinity;
  for (const y of ys) {
    for (const x of xs) {
      const under = (boxes: Box[]) => boxes.reduce((sum, box) => sum + overlap({ x, y, ...size }, box), 0);
      const far = Math.hypot(x + size.w / 2 - target.x, y + size.h / 2 - target.y);
      const next = under(keep) * 1e6 + under(avoid) * 1e2 + far;
      if (next < score) {
        score = next;
        best = { x, y };
      }
    }
  }
  return { x: Math.round(best.x), y: Math.round(best.y) };
}
