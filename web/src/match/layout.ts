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

/** A name in the pieces a line may hold: words, ending after a hyphen or slash. */
export const words = (name: string) => name.match(/[^\s/-]+[/-]?|[/-]|\s+/g) ?? [];

let canvas: CanvasRenderingContext2D | null | undefined;

/** The width of bold text in the page's font; a guess where there is no page. */
function measure(text: string, font: number): number {
  canvas ??= typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
  if (!canvas) return text.length * font * 0.6;
  canvas.font = `700 ${font}px system-ui, sans-serif`;
  return canvas.measureText(text).width;
}

/** The name strip of one card: its text size, its lines, and the height a tap
 * has. No word is ever broken: the type gets smaller for a long one. */
export function strip(name: string, width: number, { touch }: Sizing) {
  const base = touch ? 11.5 : Math.max(11.5, Math.min(19, Math.round(width * 0.072)));
  const inner = width - 10;
  const parts = words(name).filter((part) => part.trim());
  const longest = Math.max(...parts.map((part) => measure(part, base)));
  // below 9 px a word is cut with an ellipsis instead
  const font = longest > inner ? Math.max(9, Math.floor((base * inner * 2) / longest) / 2) : base;
  // the count stands at the right of the first line, a change under it
  const taken = font * 2.2;
  const space = measure(" ", font);
  let lines = 1;
  let used = 0;
  for (const part of words(name)) {
    if (!part.trim()) {
      used += space;
      continue;
    }
    const wide = Math.min(measure(part, font), inner);
    while (used + wide > inner - (lines <= 2 ? taken : 0) && (used > 0 || lines <= 2)) {
      lines++;
      used = 0;
    }
    used += wide;
  }
  lines = Math.max(2, lines);
  const text = Math.ceil(lines * font * 1.2) + 4;
  return { font, height: Math.max(text, touch ? Math.round(cardHeight(width) * 0.14) : 44) };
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
