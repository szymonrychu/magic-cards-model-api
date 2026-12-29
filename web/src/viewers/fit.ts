/** How large the cards of a window are. Pure: cards per lane and the room in,
 * card width and columns out. A plain grid is one lane. */
export interface Size {
  w: number;
  h: number;
}

export interface FitLane {
  count: number;
  /** A cell is never narrower than this, or than this many cards. */
  least?: number;
  scale?: number;
  /** What stands under each card. */
  below?: number;
}

export interface FitRules {
  min: number;
  max: number;
  /** Height of a card over its width. */
  ratio: number;
  gap: number;
  /** A lane's own sides, and the space between lanes. */
  side?: number;
  between?: number;
  head?: number;
}

export interface Fit {
  width: number;
  columns: number[];
  cells: number[];
  w: number;
  h: number;
  scrolls: boolean;
}

function at(lanes: FitLane[], width: number, box: Size, rules: FitRules): Fit {
  const { gap, side = 0, between = 0, head = 0, ratio } = rules;
  const cells = lanes.map((l) => Math.round(Math.max(width * (l.scale ?? 1), l.least ?? 0)));
  const columns = lanes.map(() => 1);
  const rows = (i: number) => Math.ceil(lanes[i].count / columns[i]);
  const tall = (i: number) => rows(i) * (width * ratio + (lanes[i].below ?? 0) + gap);
  let used = cells.reduce((sum, c) => sum + c + side, between * (lanes.length - 1));
  for (;;) {
    // the tallest lane that can still take a column
    const next = lanes
      .map((_, i) => i)
      .filter((i) => columns[i] < lanes[i].count && used + cells[i] + gap <= box.w)
      .sort((a, b) => tall(b) - tall(a))[0];
    if (next === undefined) break;
    columns[next]++;
    used += cells[next] + gap;
  }
  // no wider than the same rows need
  lanes.forEach((l, i) => (columns[i] = Math.max(1, Math.ceil(l.count / Math.max(1, rows(i))))));
  const w = columns.reduce((sum, k, i) => sum + k * cells[i] + (k - 1) * gap + side, between * (lanes.length - 1));
  const h = head + Math.ceil(Math.max(0, ...lanes.map((_, i) => tall(i) - gap)));
  return { width, columns, cells, w, h, scrolls: h > box.h };
}

/** `boxes` are the rooms to be had, the preferred one first: the window grows
 * before the cards shrink, and they shrink before anything scrolls. */
export function fit(lanes: FitLane[], boxes: Size[], rules: FitRules): Fit {
  for (const box of boxes) {
    const found = at(lanes, rules.max, box, rules);
    if (!found.scrolls) return found;
  }
  const box = boxes[boxes.length - 1];
  for (let width = rules.max - 2; width > rules.min; width -= 2) {
    const found = at(lanes, width, box, rules);
    if (!found.scrolls) return found;
  }
  const least = at(lanes, rules.min, box, rules);
  if (!least.scrolls) return least;
  // cut through a row of cards, so that it shows that more follows
  const row = rules.min * rules.ratio + Math.max(0, ...lanes.map((l) => l.below ?? 0)) + rules.gap;
  const head = rules.head ?? 0;
  const whole = Math.max(0, Math.floor((box.h - head - row / 2) / row));
  return { ...least, h: Math.round(Math.min(box.h, head + (whole + 0.5) * row)) };
}
