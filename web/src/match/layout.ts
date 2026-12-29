/** How the columns of the two boards are arranged and how large their cards are. */
import type { Entry } from "../lobby/model";

export type Column = { title: string; cards: Entry[] };
export type Sizing = { touch: boolean };

export const GAP = 6;
export const BETWEEN = 24;
const HEAD = 26;
const CAPTION = 22;

export const faceOf = (width: number) => (width < 130 ? "tile" : "whole");
export const cardHeight = (width: number) => Math.round(width * (faceOf(width) === "tile" ? 1.15 : 1.4));

/** The name strip of one card: its text size, its lines, and the height a tap has. */
export function strip(name: string, width: number, { touch }: Sizing) {
  const font = touch ? 11.5 : Math.max(11.5, Math.min(19, Math.round(width * 0.072)));
  const perLine = (width - 10) / (font * 0.58);
  // a narrow card needs a third line for a long name
  const lines = name.length + 5 > perLine * 1.8 ? 3 : 2;
  const text = Math.ceil(lines * font * 1.2) + 4;
  return { font, lines, height: Math.max(text, touch ? Math.round(cardHeight(width) * 0.14) : 44) };
}

/** Where each card of a pile starts, and last where the next would. */
export const tops = (cards: Entry[], width: number, sizing: Sizing) =>
  cards.reduce<number[]>((all, card) => [...all, all[all.length - 1] + strip(card.name, width, sizing).height], [0]);

function zoneHeight(columns: Column[], width: number, perRow: number, sizing: Sizing): number {
  let height = HEAD;
  for (let i = 0; i < columns.length; i += perRow) {
    const piles = columns.slice(i, i + perRow).map((c) => tops(c.cards, width, sizing)[c.cards.length - 1]);
    height += CAPTION + Math.max(...piles) + cardHeight(width);
  }
  return height;
}

export type Fit = { width: number; beside: boolean; main: number; side: number };

/** The largest cards at which both boards are in sight at once, with the number
 * of columns of each in a row. Null when not even small ones are. */
export function fit(main: Column[], side: Column[], box: { width: number; height: number }, sizing: Sizing): Fit | null {
  let best: Fit | null = null;
  const mains = Math.max(1, main.length);
  const sides = Math.max(1, side.length);
  for (const beside of [true, false]) {
    for (let m = 1; m <= mains; m++) {
      for (let s = 1; s <= sides; s++) {
        const across = beside ? m + s : Math.max(m, s);
        const widest = Math.min(330, Math.floor((box.width - (beside ? BETWEEN : 0)) / across) - GAP);
        for (let width = widest; width >= Math.max(80, (best?.width ?? 0) + 1); width -= 2) {
          const heights = [zoneHeight(main, width, m, sizing), zoneHeight(side, width, s, sizing)];
          const height = beside ? Math.max(...heights) : heights[0] + heights[1] + BETWEEN;
          if (height > box.height) continue;
          best = { width, beside, main: m, side: s };
          break;
        }
      }
    }
  }
  return best;
}
