/** Where everything on the board goes: a pure function from the box and the
 * cards' shapes to whole-pixel rectangles. Nothing is measured from content, so
 * the zones depend on the box alone and only card sizes within a row on counts. */

import { nameSize } from "../cards/describe";

export type Form = "desk-landscape" | "desk-portrait" | "phone-portrait" | "phone-landscape";
export type Face = "tile" | "whole";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** One place in a row: a card, or a pile, with what is tucked behind it. */
export interface Slot {
  tapped: boolean;
  /** Tapped flag of each card tucked behind, nearest first. */
  under: boolean[];
  pile: boolean;
  /** Never covered: an attacker, a blocker, or a card something points at. */
  open?: boolean;
}

export interface Placed {
  /** The slot's footprint, relative to its zone. */
  x: number;
  y: number;
  w: number;
  h: number;
  /** Size of an upright card in this row. */
  cardW: number;
  cardH: number;
  /** Top left of each card's upright box inside the footprint: a tapped card
   * turns about that box's centre. */
  host: { x: number; y: number };
  under: { x: number; y: number }[];
  backs: { x: number; y: number }[];
  /** When the next card covers its right side: the width left in sight. */
  visible?: number;
  /** When the card before covers its left side: the width out of sight. */
  hidden?: number;
  /** Which card lies on which, among the row's. */
  z: number;
}

export type RowName = "oppLands" | "oppCreatures" | "myCreatures" | "myLands";

export interface LayoutInput {
  width: number;
  height: number;
  safe?: Partial<Insets>;
  rows: Record<RowName, Slot[]>;
  hand: number;
  oppHand: number;
  /** How many of their hand cards we know; they come first, to be read. */
  oppKnown?: number;
  /** "auto": tiles on phones, whole cards elsewhere. */
  face?: Face | "auto";
  /** Their hand face up, where the layout has room for it (the replay). */
  openHand?: boolean;
}

export type ZoneName =
  | RowName
  | "oppPanel"
  | "myPanel"
  | "oppHand"
  | "myHand"
  | "turn"
  | "phase"
  | "strip"
  | "main"
  | "passUntil"
  | "more"
  | "menu"
  | "logButton"
  | "notices"
  | "undo"
  | "keep"
  | "decklist"
  | "sideboard";

export interface Layout {
  form: Form;
  face: Face;
  /** Card height over width. */
  aspect: number;
  /** Base font size for the chrome. */
  font: number;
  zones: Record<ZoneName, Rect | null>;
  /** Places of the pop-ups; none of them moves a zone. */
  slots: { stack: Rect; preview: Rect | null; log: Rect; buddy: Rect; message: Rect };
  stripColumns: number;
  rows: Record<RowName, Placed[]>;
  /** Rows so full that upright cards cover each other too. */
  squeezed: Record<RowName, boolean>;
  /** How far an attacker or blocker moves towards the middle. */
  lift: number;
  hand: Rect[];
  oppHand: Rect[];
  /** `oppHand` places cards to read, not backs. */
  oppOpen: boolean;
  /** Else: how many of its first places are name tiles of cards we know. */
  oppKnown: number;
}

export const WHOLE_ASPECT = 88 / 63;
export const TILE_ASPECT = 1.25;
export const MAX_CARD = 300;
export const MIN_PHONE_CARD = 44;
export const MIN_DESK_CARD = 60;
const MIN_CARD = 20;
/** The least of a covered card left in sight, so that its name can be read. */
const MIN_SHOWN = 0.4;
/** Tucked cards show their name above and beside the card in front. */
export const TUCK_X = 0.08;
export const TUCK_Y = 0.17;
/** The most of the card before it a card covers before the row's cards shrink. */
const COVER = 0.45;
const TWO_LINES_BELOW = 60;

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
const rect = (x: number, y: number, w: number, h: number): Rect => ({
  x: Math.round(x),
  y: Math.round(y),
  w: Math.max(0, Math.round(x + w) - Math.round(x)),
  h: Math.max(0, Math.round(y + h) - Math.round(y)),
});

export function layoutForm(width: number, height: number): Form {
  if (Math.min(width, height) < 500) return height >= width ? "phone-portrait" : "phone-landscape";
  return width / height < 0.9 ? "desk-portrait" : "desk-landscape";
}

/** Equal cards pile from this many. */
export function pileThreshold(form: Form): number {
  return form.startsWith("phone") ? 2 : 4;
}

/** Rows stacked in `area`: a `fixed` row keeps its height, the rest share what is left by weight. */
function column<K extends string>(area: Rect, gap: number, rows: [K, number, "fixed" | "flex"][]): Record<K, Rect> {
  const fixed = rows.reduce((sum, [, v, kind]) => sum + (kind === "fixed" ? v : 0), 0) + gap * (rows.length - 1);
  const weight = rows.reduce((sum, [, v, kind]) => sum + (kind === "flex" ? v : 0), 0);
  const free = Math.max(0, area.h - fixed);
  const out = {} as Record<K, Rect>;
  let y = area.y;
  for (const [name, value, kind] of rows) {
    const h = kind === "fixed" ? value : (free * value) / weight;
    out[name] = rect(area.x, y, area.w, h);
    y += h + gap;
  }
  return out;
}

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A card's visual box, from the top left of the host's upright box. */
function visual(tapped: boolean, dx: number, dy: number, w: number, h: number): Box {
  return tapped ? { x: dx + (w - h) / 2, y: dy + (h - w) / 2, w: h, h: w } : { x: dx, y: dy, w, h };
}

function shape(slot: Slot, w: number, h: number): Placed {
  const tx = Math.round(w * TUCK_X);
  const ty = Math.round(w * TUCK_Y);
  // A title shows along the top, of a tapped card along the right.
  const under = slot.under.map((tapped, i) => ({ tapped, dx: (i + 1) * (tapped ? ty : tx), dy: -(i + 1) * (tapped ? tx : ty) }));
  const backs = slot.pile ? [1, 2].map((k) => ({ dx: Math.round(k * w * 0.05), dy: -Math.round(k * w * 0.03) })) : [];
  const front = visual(slot.tapped, 0, 0, w, h);
  // Under cards sit against the front card as seen, whichever way each is turned.
  const seen = [
    front,
    ...under.map((u) => ({
      x: front.x + u.dx,
      y: front.y + u.dy,
      w: u.tapped ? h : w,
      h: u.tapped ? w : h,
    })),
    ...backs.map((b) => ({ ...front, x: front.x + b.dx, y: front.y + b.dy })),
  ];
  const left = Math.floor(Math.min(...seen.map((b) => b.x)));
  const top = Math.floor(Math.min(...seen.map((b) => b.y)));
  const right = Math.ceil(Math.max(...seen.map((b) => b.x + b.w)));
  const bottom = Math.ceil(Math.max(...seen.map((b) => b.y + b.h)));
  const upright = (box: Box, tapped: boolean) => ({
    x: Math.round(box.x - left - (tapped ? (w - h) / 2 : 0)),
    y: Math.round(box.y - top - (tapped ? (h - w) / 2 : 0)),
  });
  return {
    z: 0,
    x: 0,
    y: 0,
    w: right - left,
    h: bottom - top,
    cardW: w,
    cardH: h,
    host: upright(front, slot.tapped),
    under: under.map((u, i) => upright(seen[1 + i], u.tapped)),
    backs: backs.map((_, i) => upright(seen[1 + under.length + i], slot.tapped)),
  };
}

interface Fit {
  w: number;
  squeezed?: boolean;
  lines: Placed[][];
}

/** Take up to `need` from the places given, the same from each, none past its limit. */
function share(need: number, limits: number[], taken: number[], places: number[]): number {
  let left = need;
  let open = places;
  while (left > 0.01 && open.length) {
    const each = left / open.length;
    for (const i of open) {
      const more = Math.min(each, limits[i] - taken[i]);
      taken[i] += more;
      left -= more;
    }
    open = open.filter((i) => limits[i] - taken[i] > 0.01);
  }
  return left;
}

interface Squeeze {
  xs: number[];
  /** The most any card covers of the one before it, in pixels. */
  cover: number;
  upright: boolean;
}

/** Whether the card before the boundary lies on the one after it: a tapped card
 * lies on its right neighbour, whose name it leaves at the top, and under the
 * card before it. Upright cards lie on the card before them. */
const leftOnTop = (slots: Slot[], i: number) => slots[i - 1].tapped || slots[i].tapped;

/** The card that is covered where cards `i - 1` and `i` overlap. */
const under = (slots: Slot[], i: number) => (leftOnTop(slots, i) ? i : i - 1);

/** The share of the row's measure a boundary may take from the card it covers: a
 * card covered from both sides gives half to each. */
function part(slots: Slot[], i: number): number {
  const j = under(slots, i);
  return j > 0 && j < slots.length - 1 && leftOnTop(slots, j) && !leftOnTop(slots, j + 1) ? 0.5 : 1;
}

/** One line of the row no wider than `width`, closed up only as far as that
 * takes: first the gaps, then tapped cards give way, then upright ones, all of
 * a kind by the same amount. A card that is held open is never covered. */
function close(
  shapes: Placed[],
  slots: Slot[],
  width: number,
  gap: number,
  limit: number,
  keep: boolean,
): Squeeze | null {
  const n = shapes.length;
  let need = shapes.reduce((sum, s) => sum + s.w, gap * (n - 1)) - width;
  // how far each card may move towards the one before it
  const taken = shapes.map(() => 0);
  if (need > 0) {
    const places = Array.from({ length: n - 1 }, (_, i) => i + 1);
    const gaps = shapes.map(() => gap);
    need = share(need, gaps, taken, places);
    const limits = shapes.map((_, i) => {
      if (!i) return gap;
      const j = under(slots, i);
      // by the card's width: a tapped one keeps its name, power and toughness above the cover
      return keep && slots[j].open ? gap : gap + Math.floor(shapes[j].cardW * limit * part(slots, i));
    });
    need = share(need, limits, taken, places.filter((i) => slots[under(slots, i)].tapped));
    need = share(need, limits, taken, places.filter((i) => !slots[under(slots, i)].tapped));
    if (need > 0.01) return null;
  }
  const xs: number[] = [];
  let x = 0;
  let cover = 0;
  let upright = false;
  shapes.forEach((s, i) => {
    if (i) x += shapes[i - 1].w + gap - taken[i];
    xs.push(Math.round(x));
    const over = taken[i] - gap;
    if (over > cover) cover = over;
    if (over >= 1 && !slots[under(slots, i)].tapped) upright = true;
  });
  return { xs, cover, upright };
}

/** `close`, tighter until no card sticks out: a tapped card is wider than the
 * upright one that follows it, so the last card may not reach furthest. */
function squeeze(
  shapes: Placed[],
  slots: Slot[],
  width: number,
  gap: number,
  limit: number,
  keep: boolean,
): Squeeze | null {
  let target = width;
  for (;;) {
    const found = close(shapes, slots, target, gap, limit, keep);
    if (!found) return null;
    const over = Math.max(...shapes.map((s, i) => found.xs[i] + s.w)) - width;
    if (over <= 0) return found;
    target -= over;
  }
}

/** The row in one line, or in the two that cover the least. */
function arrange(
  shapes: Placed[],
  slots: Slot[],
  width: number,
  gap: number,
  limit: number,
  keep: boolean,
  maxLines: number,
): { lines: Placed[][]; upright: boolean } | null {
  if (shapes.some((s) => s.w > width)) return null;
  const whole = squeeze(shapes, slots, width, gap, limit, keep);
  let best = whole && { cuts: [0], parts: [whole], cover: whole.cover };
  if (maxLines > 1 && (!best || best.cover > 0)) {
    for (let cut = 1; cut < shapes.length; cut++) {
      const first = squeeze(shapes.slice(0, cut), slots.slice(0, cut), width, gap, limit, keep);
      const second = squeeze(shapes.slice(cut), slots.slice(cut), width, gap, limit, keep);
      if (!first || !second) continue;
      const cover = Math.max(first.cover, second.cover);
      // of equal splits the fuller first line, so that it reads in order
      if (!best || cover < best.cover || (cover === best.cover && best.cuts.length > 1)) {
        best = { cuts: [0, cut], parts: [first, second], cover };
      }
    }
  }
  if (!best) return null;
  const { cuts, parts } = best;
  const lines = cuts.map((from, line) => {
    const part = shapes.slice(from, cuts[line + 1]);
    part.forEach((item, i) => (item.x = parts[line].xs[i]));
    return part;
  });
  return { lines, upright: parts.some((p) => p.upright) };
}

/** The last resort of a row too full for any measure: every card is covered by
 * the same share of its width until the widest right edge is inside. Cards held
 * open stay whole while the others can make up for it. */
function pack(shapes: Placed[], slots: Slot[], width: number): Placed[] {
  const place = (keep: boolean) => {
    const covers = shapes.map((_, i) => {
      if (!i) return 0;
      const j = under(slots, i);
      return keep && slots[j].open ? 0 : shapes[j].cardW * part(slots, i);
    });
    const all = shapes.reduce((sum, s) => sum + s.w, 0);
    const may = covers.reduce((sum, c) => sum + c, 0);
    const k = Math.max(0, all - width) / (may || 1);
    if (k > 1) return false;
    let x = 0;
    shapes.forEach((s, i) => {
      if (i) x += shapes[i - 1].w - covers[i] * k;
      s.x = Math.floor(x);
    });
    return true;
  };
  if (!place(true)) place(false);
  return shapes;
}

/** The largest cards at which the row fits, closing up before shrinking. At the
 * floor the cards cover more of each other; only when too little would be left
 * in sight do they shrink below it. Without `spread` upright cards stay clear. */
function fitRow(
  slots: Slot[],
  area: Rect,
  aspect: number,
  max: number,
  floor: number,
  maxLines: number,
  spread: boolean,
): Fit | null {
  if (!slots.length) return { w: 0, lines: [] };
  const top = Math.max(floor, Math.min(max, Math.floor(area.h / aspect)));
  for (let w = top; w >= floor; w--) {
    const h = Math.round(w * aspect);
    const gap = Math.max(3, Math.round(w * 0.07));
    const shapes = slots.map((slot) => shape(slot, w, h));
    const found = arrange(shapes, slots, area.w, gap, COVER, true, maxLines);
    if (!found || (!spread && found.upright)) continue;
    const { lines } = found;
    const tall = lines.reduce((sum, line) => sum + Math.max(...line.map((s) => s.h)), gap * (lines.length - 1));
    if (tall <= area.h) return { w, lines, squeezed: found.upright };
  }
  if (!spread) return null;
  const phone = floor < MIN_DESK_CARD;
  let fit: Fit = { w: 0, lines: [] };
  for (let w = Math.max(MIN_CARD, Math.min(floor, Math.floor(area.h / aspect))); w >= MIN_CARD; w--) {
    const shapes = slots.map((slot) => shape(slot, w, Math.round(w * aspect)));
    // held cards stay clear; the others cover each other more before the cards shrink
    const found =
      arrange(shapes, slots, area.w, 3, 1 - MIN_SHOWN, true, 1) ??
      (phone ? arrange(shapes, slots, area.w, 3, 1, true, 1) : null);
    fit = { w, lines: found?.lines ?? [pack(shapes, slots, area.w)], squeezed: true };
    // a phone keeps its cards as large as they are tappable
    if (phone || (found && Math.max(...shapes.map((s) => s.h)) <= area.h)) break;
  }
  return fit;
}

function placeRow(
  slots: Slot[],
  zone: Rect,
  aspect: number,
  lift: number,
  side: "opp" | "my",
  twoLines: boolean,
  floor: number,
): { placed: Placed[]; squeezed: boolean } {
  const area = { ...zone, w: zone.w - 4, h: zone.h - lift - 2 };
  let fit = fitRow(slots, area, aspect, MAX_CARD, floor, 1, false);
  if (twoLines && slots.length > 1 && (fit?.w ?? 0) < TWO_LINES_BELOW) {
    const two = fitRow(slots, area, aspect, MAX_CARD, floor, 2, false);
    // no smaller and covering less: two lines
    if (two && two.w >= (fit?.w ?? 0)) fit = two;
  }
  const spread = fitRow(slots, area, aspect, MAX_CARD, floor, 1, true)!;
  if (!fit || (spread.w > fit.w && !(twoLines && fit.lines.length > 1))) fit = spread;
  const gap = Math.max(3, Math.round(fit.w * 0.07));
  // the row's first card of each line, to find a card's neighbours among the slots
  const first = fit.lines.map((_, i) => fit.lines.slice(0, i).reduce((sum, line) => sum + line.length, 0));
  // the line nearest the middle holds the row's first slots
  const lines = side === "opp" ? [...fit.lines].reverse() : fit.lines;
  const heights = lines.map((line) => Math.max(...line.map((s) => s.h)));
  const total = heights.reduce((sum, h) => sum + h, gap * Math.max(0, lines.length - 1));
  const free = Math.max(0, zone.h - lift - total);
  let y = (side === "opp" ? 0 : lift) + Math.floor(free / 2);
  lines.forEach((line, i) => {
    const width = Math.max(...line.map((s) => s.x + s.w));
    const x0 = Math.max(0, Math.floor((zone.w - width) / 2));
    for (const item of line) {
      item.x += x0;
      item.y = y + Math.floor((heights[i] - item.h) / 2);
    }
    y += heights[i] + gap;
    const from = first[fit.lines.indexOf(line)];
    line.forEach((item, at) => {
      item.z = at ? item.z : slots.length;
      const next = line[at + 1];
      if (!next) return;
      const onTop = leftOnTop(slots, from + at + 1);
      next.z = item.z + (onTop ? -1 : 1);
      const over = item.x + item.w - next.x;
      if (over <= Math.max(2, item.cardW * 0.04)) return;
      if (onTop) next.hidden = over;
      else item.visible = next.x - item.x;
    });
  });
  // back to the order the slots came in
  return { placed: fit.lines.flat(), squeezed: !!fit.squeezed };
}

/** Cards side by side in a strip, closing up over each other when it is full. */
function strip(count: number, zone: Rect, w: number, aspect: number, spread: number): Rect[] {
  const h = Math.round(w * aspect);
  const step = count > 1 ? Math.min(w * spread, Math.max(0, zone.w - w - 4) / (count - 1)) : 0;
  const x0 = (zone.w - (w + step * (count - 1))) / 2;
  return Array.from({ length: count }, (_, i) => ({ x: Math.floor(x0 + i * step), y: 2, w, h }));
}

interface Frame {
  zones: Record<ZoneName, Rect | null>;
  slots: Layout["slots"];
  stripColumns: number;
  /** The hand lies half below its zone, to be raised by a tap. */
  halfHand: boolean;
}

/** The least width of a known card's tile, the height of a line of them, and the
 * width per card under which a wider screen gives them a second line. */
const KNOWN_WIDTH = 46;
const KNOWN_HEIGHT = 28;
const KNOWN_PITCH = 72;

/** The height their hand's row needs for the cards we know, on one or two lines. */
const knownHeight = (known: number, width: number) =>
  known ? Math.min(2, Math.ceil(known / Math.max(1, Math.floor(width / KNOWN_PITCH)))) * KNOWN_HEIGHT + 4 : 0;

/** The widest a known card's tile is in the table's letters, and the height of
 * an upright tile that wide. */
const knownWidest = (letters: number) => 48 * (letters / 8);
const uprightHeight = (letters: number) => Math.round(knownWidest(letters) * 1.2);

/** Their row where it has height for upright cards; a low window gives a tenth
 * of its own, so that the cards on the table stay large. */
const uprightRow = (known: number, letters: number, height: number) =>
  known ? Math.min(uprightHeight(letters) + 4, Math.round(height * 0.1)) : 0;

/** Their hand with cards we know: small cards with a name, then the rest as
 * overlapping backs. Two lines only when one cannot hold them. */
function knownStrip(total: number, known: number, zone: Rect, letters: number, land: number): Rect[] {
  const gap = 2;
  const backs = total - known;
  const height = (lines: number) => Math.min(Math.max(70, uprightHeight(letters)), Math.floor((zone.h - (lines > 1 ? 0 : gap)) / lines) - gap);
  const back = (h: number) => {
    const w = Math.round(h / WHOLE_ASPECT);
    const step = backs > 1 ? Math.min(w * 0.35, (zone.w * 0.25) / (backs - 1)) : 0;
    return { w, step, tail: backs ? w + step * (backs - 1) + gap : 0 };
  };
  const one = known * (KNOWN_WIDTH + gap) - gap + back(height(1)).tail <= zone.w - 4;
  const lines = one ? 1 : clamp(2, 1, Math.max(1, Math.floor(zone.h / (KNOWN_HEIGHT + gap))));
  const h = height(lines);
  const each = Math.ceil(known / lines);
  const last = known - each * (lines - 1);
  const { w: backW, step, tail } = back(h);
  const fit = (count: number, room: number) => Math.floor((room - 4 - gap * (count - 1)) / count);
  // no wider than a card looks, nor than a land, but wide enough to read and tap
  const widest = Math.max(KNOWN_WIDTH, Math.floor(Math.min(Math.max(knownWidest(letters), h / 1.2), h * 1.7, land)));
  const w = Math.max(8, Math.min(widest, fit(each, zone.w), fit(last, zone.w - tail)));
  const out: Rect[] = [];
  let x = 0;
  for (let line = 0; line < lines; line++) {
    const count = line === lines - 1 ? last : each;
    x = Math.floor((zone.w - count * (w + gap) + gap - (line === lines - 1 ? tail : 0)) / 2);
    for (let i = 0; i < count; i++, x += w + gap) out.push({ x, y: 2 + line * (h + gap), w, h });
  }
  for (let i = 0; i < backs; i++) out.push({ x: Math.floor(x + i * step), y: 2 + (lines - 1) * (h + gap), w: backW, h });
  return out;
}

/** The height of their hand's row when its cards are to be read. */
const openRow = (B: Rect) => clamp(B.h * 0.13, 70, MAX_CARD * WHOLE_ASPECT + 4);

function deskLandscape(B: Rect, u: number, g: number, open: boolean, known: number, letters: number): Frame {
  const narrow = B.w < 900;
  const left = narrow ? clamp(B.w * 0.14, 80, 120) : clamp(B.w * 0.11, 120, 17 * u);
  const right = narrow ? clamp(B.w * 0.2, 96, 180) : clamp(B.w * 0.2, 200, 1150);
  const mid = rect(B.x + left + g, B.y, B.w - left - right - 2 * g, B.h);
  const hand = Math.min(B.h * 0.18, MAX_CARD * WHOLE_ASPECT + 4);
  // a narrow middle has no room beside the strip for the two labels
  const stacked = mid.w < 640;
  const stripColumns = stacked && mid.w < 12 * 28 ? 6 : 12;
  const labelRow = stacked ? 22 : 0;
  const track = stacked
    ? labelRow + 2 + (stripColumns === 6 ? 68 : 40)
    : clamp(u * 4.2, 46, Math.max(46, B.h * 0.085));
  const rows = column(mid, g, [
    ["oh", open ? openRow(B) : Math.max(clamp(B.h * 0.05, 24, 120), knownHeight(known, mid.w), uprightRow(known, letters, B.h)), "fixed"],
    ["ol", 0.72, "flex"],
    ["oc", 1, "flex"],
    ["ph", track, "fixed"],
    ["mc", 1, "flex"],
    ["ml", 0.72, "flex"],
    ["mh", hand, "fixed"],
  ]);
  const button = clamp(u * 2.6, 44, 64);
  const col = column(rect(B.x, B.y, left, B.h), g, [
    ["op", 1, "flex"],
    ["mp", 1, "flex"],
    ["until", button, "fixed"],
    ["tools", button, "fixed"],
    ["main", clamp(B.h * 0.11, 56, 200), "fixed"],
  ]);
  const side = rect(B.x + B.w - right, B.y, right, B.h);
  const rail = column(side, g, [
    ["menu", button, "fixed"],
    ["decks", button, "fixed"],
    ["rail", 1, "flex"],
    ["log", button, "fixed"],
  ]);
  const label = clamp(mid.w * 0.15, 96, 13 * u);
  return {
    zones: {
      oppHand: rows.oh,
      oppLands: rows.ol,
      oppCreatures: rows.oc,
      turn: stacked ? rect(mid.x, rows.ph.y, mid.w / 2 - 2, labelRow) : rect(mid.x, rows.ph.y, label, rows.ph.h),
      strip: stacked
        ? rect(mid.x, rows.ph.y + labelRow + 2, mid.w, rows.ph.h - labelRow - 2)
        : rect(mid.x + label + 4, rows.ph.y, mid.w - 2 * label - 8, rows.ph.h),
      phase: stacked
        ? rect(mid.x + mid.w / 2 + 2, rows.ph.y, mid.w / 2 - 2, labelRow)
        : rect(mid.x + mid.w - label, rows.ph.y, label, rows.ph.h),
      myCreatures: rows.mc,
      myLands: rows.ml,
      myHand: rows.mh,
      oppPanel: col.op,
      myPanel: col.mp,
      passUntil: col.until,
      undo: rect(col.tools.x, col.tools.y, col.tools.w / 2 - 1, col.tools.h),
      keep: rect(col.tools.x + col.tools.w / 2 + 1, col.tools.y, col.tools.w / 2 - 1, col.tools.h),
      main: col.main,
      menu: rail.menu,
      // our deck and sideboard under the toolbar
      decklist: rect(rail.decks.x, rail.decks.y, rail.decks.w / 2 - 2, rail.decks.h),
      sideboard: rect(rail.decks.x + rail.decks.w / 2 + 2, rail.decks.y, rail.decks.w / 2 - 2, rail.decks.h),
      more: null,
      logButton: rect(rail.log.x, rail.log.y, rail.log.w / 2 - 2, rail.log.h),
      notices: rect(rail.log.x + rail.log.w / 2 + 2, rail.log.y, rail.log.w / 2 - 2, rail.log.h),
    },
    slots: {
      stack: rail.rail,
      preview: rail.rail,
      log: rail.rail,
      buddy: rail.rail,
      // the foot of our numbers box
      message: rect(col.mp.x + 2, col.mp.y + col.mp.h - 40, col.mp.w - 4, 38),
    },
    stripColumns,
    halfHand: false,
  };
}

/** The strip at the right edge over the opponent's rows, where a pop-up lies in portrait. */
function floating(B: Rect, from: Rect, to: Rect, w: number): Rect {
  return rect(B.x + B.w - w, from.y, w, to.y + to.h - from.y);
}

function deskPortrait(B: Rect, u: number, g: number, open: boolean, known: number, letters: number): Frame {
  const bar = clamp(B.h * 0.075, 56, 140);
  const rows = column(B, g, [
    ["op", bar, "fixed"],
    ["oh", open ? openRow(B) * 0.8 : Math.max(clamp(B.h * 0.035, 24, 90), knownHeight(known, B.w), uprightRow(known, letters, B.h)), "fixed"],
    ["ol", 0.72, "flex"],
    ["oc", 1.45, "flex"],
    ["st", clamp(u * 1.8, 44, 64), "fixed"],
    ["ph", clamp(u * 4.6, 54, 120), "fixed"],
    ["mc", 1.45, "flex"],
    ["ml", 0.72, "flex"],
    ["mh", Math.min(B.h * 0.15, MAX_CARD * WHOLE_ASPECT + 4), "fixed"],
    ["mp", bar, "fixed"],
  ]);
  const button = clamp(u * 7, 90, 220);
  const main = clamp(B.w * 0.26, 110, 360);
  const st = rows.st;
  return {
    zones: {
      oppPanel: rows.op,
      oppHand: rows.oh,
      oppLands: rows.ol,
      oppCreatures: rows.oc,
      turn: rect(st.x, st.y, st.w * 0.12, st.h),
      logButton: rect(st.x + st.w * 0.41, st.y, st.w * 0.1, st.h),
      menu: rect(st.x + st.w * 0.52, st.y, st.w * 0.1, st.h),
      notices: rect(st.x + st.w * 0.63, st.y, st.w * 0.13, st.h),
      keep: rect(st.x + st.w * 0.77, st.y, st.w * 0.11, st.h),
      phase: rect(st.x + st.w * 0.89, st.y, st.w * 0.11, st.h),
      decklist: null,
      sideboard: null,
      strip: rows.ph,
      myCreatures: rows.mc,
      myLands: rows.ml,
      myHand: rows.mh,
      myPanel: rect(rows.mp.x, rows.mp.y, rows.mp.w - main - 2 * button - 3 * g, rows.mp.h),
      undo: rect(rows.mp.x + rows.mp.w - main - 2 * button - 2 * g, rows.mp.y, button, rows.mp.h),
      passUntil: rect(rows.mp.x + rows.mp.w - main - button - g, rows.mp.y, button, rows.mp.h),
      main: rect(rows.mp.x + rows.mp.w - main, rows.mp.y, main, rows.mp.h),
      more: null,
    },
    slots: {
      stack: floating(B, rows.ol, rows.oc, clamp(B.w * 0.3, 170, 420)),
      preview: null,
      log: rect(B.x + B.w * 0.15, rows.oc.y, B.w * 0.7, rows.mc.y + rows.mc.h - rows.oc.y),
      buddy: rect(B.x, rows.ph.y - 4, B.w, rows.ph.h + 8),
      message: rect(st.x + st.w * 0.13, st.y, st.w * 0.27, st.h),
    },
    stripColumns: 12,
    halfHand: false,
  };
}

/** Under this height an upright phone has no row to spare for their hand. */
const PHONE_OPEN = 620;

function phonePortrait(B: Rect, u: number, g: number, open: boolean, known: number): Frame {
  // a row of its own for cards to read, else it is a corner of their bar
  const row = (open && B.h >= PHONE_OPEN) || known ? 60 : 0;
  const room = row > 0;
  const bar = clamp(B.h * 0.075, 44, 72);
  const rows = column(B, g, [
    ["op", bar, "fixed"],
    ...(room ? ([["oh", row, "fixed"]] as [string, number, "fixed"][]) : []),
    ["ol", 0.8, "flex"],
    ["oc", 1.4, "flex"],
    ["st", clamp(u * 1.8, 20, 28), "fixed"],
    ["ph", clamp(u * 3, 32, 44), "fixed"],
    ["mc", 1.4, "flex"],
    ["ml", 0.8, "flex"],
    ["mh", Math.min(B.h * 0.145, 180), "fixed"],
    ["mp", Math.max(52, bar), "fixed"],
  ]);
  const hand = clamp(B.w * 0.24, 80, 160);
  const button = 44;
  const main = clamp(B.w * 0.26, 88, 150);
  const mp = rows.mp;
  return {
    zones: {
      oppPanel: rect(B.x, rows.op.y, room ? B.w : B.w - hand - g, rows.op.h),
      oppHand: room ? rows.oh : rect(B.x + B.w - hand, rows.op.y, hand, rows.op.h),
      oppLands: rows.ol,
      oppCreatures: rows.oc,
      turn: rect(B.x, rows.st.y, B.w * 0.23, rows.st.h),
      phase: rect(B.x + B.w * 0.77, rows.st.y, B.w * 0.23, rows.st.h),
      strip: rows.ph,
      myCreatures: rows.mc,
      myLands: rows.ml,
      myHand: rect(rows.mh.x, rows.mh.y, rows.mh.w - button - g, rows.mh.h),
      myPanel: rect(mp.x, mp.y, mp.w - main - 2 * button - 3 * g, mp.h),
      // beside the hand, whose cards close up: the bottom bar has no room left
      keep: rect(B.x + B.w - button, rows.mh.y, button, (rows.mh.h - g) / 2),
      undo: rect(B.x + B.w - button, rows.mh.y + (rows.mh.h + g) / 2, button, (rows.mh.h - g) / 2),
      passUntil: rect(mp.x + mp.w - main - 2 * button - 2 * g, mp.y, button, mp.h),
      more: rect(mp.x + mp.w - main - button - g, mp.y, button, mp.h),
      main: rect(mp.x + mp.w - main, mp.y, main, mp.h),
      menu: null,
      logButton: null,
      decklist: null,
      sideboard: null,
      notices: null,
    },
    slots: {
      stack: floating(B, rows.ol, rows.oc, clamp(B.w * 0.36, 122, 200)),
      preview: null,
      log: rect(B.x, rows.oc.y, B.w, rows.mc.y + rows.mc.h - rows.oc.y),
      buddy: rect(B.x, rows.st.y, B.w, rows.st.h + rows.ph.h + g),
      message: rect(B.x + B.w * 0.24, rows.st.y, B.w * 0.52, rows.st.h),
    },
    stripColumns: 12,
    halfHand: false,
  };
}

function phoneLandscape(B: Rect, known: number): Frame {
  const g = 3;
  const left = clamp(B.w * 0.14, 84, 130);
  const right = clamp(B.w * 0.2, 126, 220);
  const mid = rect(B.x + left + g, B.y, B.w - left - right - 2 * g, B.h);
  const rows = column(mid, g, [
    ["oh", Math.max(20, knownHeight(known, mid.w)), "fixed"],
    ["ol", 0.72, "flex"],
    ["oc", 1, "flex"],
    ["mc", 1, "flex"],
    ["ml", 0.72, "flex"],
    ["mh", clamp(B.h * 0.16, 52, 90), "fixed"],
  ]);
  const panel = clamp(B.h * 0.27, 92, 140);
  const label = 16;
  const top = B.y + panel + g;
  const stripTop = top + 2 * label + 2;
  const strip = rect(B.x, stripTop, left, B.y + B.h - panel - g - stripTop);
  const x = B.x + B.w - right;
  const main = clamp(B.h * 0.14, 52, 96);
  const button = 44;
  const buttonsTop = B.y + B.h - main - button - g;
  const toolsTop = buttonsTop - button - g;
  const message = rect(x, toolsTop - g - 34, right, 34);
  const rail = rect(x, B.y, right, message.y - g - B.y);
  return {
    zones: {
      oppHand: rows.oh,
      oppLands: rows.ol,
      oppCreatures: rows.oc,
      myCreatures: rows.mc,
      myLands: rows.ml,
      myHand: rows.mh,
      oppPanel: rect(B.x, B.y, left, panel),
      turn: rect(B.x, top, left, label),
      phase: rect(B.x, top + label + 1, left, label),
      strip,
      myPanel: rect(B.x, B.y + B.h - panel, left, panel),
      undo: rect(x, toolsTop, right * 0.6 - g, button),
      keep: rect(x + right * 0.6, toolsTop, right * 0.4, button),
      passUntil: rect(x, buttonsTop, right * 0.6 - g, button),
      more: rect(x + right * 0.6, buttonsTop, right * 0.4, button),
      main: rect(x, B.y + B.h - main, right, main),
      menu: null,
      logButton: null,
      decklist: null,
      sideboard: null,
      notices: null,
    },
    slots: { stack: rail, preview: rail, log: rail, buddy: rail, message },
    stripColumns: strip.h / 6 >= 30 ? 2 : strip.h / 4 >= 26 ? 3 : 4,
    halfHand: true,
  };
}

export function computeLayout(input: LayoutInput): Layout {
  const { width, height } = input;
  const safe: Insets = { top: 0, right: 0, bottom: 0, left: 0, ...input.safe };
  const form = layoutForm(width, height);
  const phone = form.startsWith("phone");
  const face: Face = !input.face || input.face === "auto" ? (phone ? "tile" : "whole") : input.face;
  const aspect = face === "tile" ? TILE_ASPECT : WHOLE_ASPECT;
  const u = clamp(Math.min(width, height) / 72, 11, 32);
  const pad = Math.round(clamp(u * 0.4, 3, 14));
  const B = rect(
    safe.left + pad,
    safe.top + pad,
    width - safe.left - safe.right - 2 * pad,
    height - safe.top - safe.bottom - 2 * pad,
  );
  const g = Math.round(clamp(width * 0.004, 3, 12));
  const open = !!input.openHand;
  const known = input.oppKnown ?? 0;
  const letters = nameSize(width, height);
  const frame =
    form === "desk-landscape"
      ? deskLandscape(B, u, g, open, known, letters)
      : form === "desk-portrait"
        ? deskPortrait(B, u, g, open, known, letters)
        : form === "phone-portrait"
          ? phonePortrait(B, u, g, open, known)
          : phoneLandscape(B, known);
  const zones = frame.zones;
  const creatureRow = zones.myCreatures!;
  const lift = Math.round(creatureRow.h * 0.07);
  const floor = phone ? MIN_PHONE_CARD : MIN_DESK_CARD;
  const twoLines = form === "phone-portrait";
  const row = (name: RowName) => {
    const creatures = name.endsWith("Creatures");
    return placeRow(
      input.rows[name],
      zones[name]!,
      aspect,
      creatures ? lift : 0,
      name.startsWith("opp") ? "opp" : "my",
      creatures && twoLines,
      floor,
    );
  };
  const mine = zones.myHand!;
  const handW = Math.max(
    phone ? MIN_PHONE_CARD : MIN_CARD,
    Math.min(MAX_CARD, Math.floor(((mine.h - 4) * (frame.halfHand ? 1.8 : 1)) / aspect), Math.floor(mine.w / 3.2)),
  );
  const theirs = zones.oppHand!;
  const oppOpen = open && form !== "phone-landscape" && (!phone || B.h >= PHONE_OPEN);
  const backW = Math.max(8, Math.min(Math.floor((theirs.h - 4) / WHOLE_ASPECT), Math.floor(theirs.w / 4)));
  const openW = Math.min(MAX_CARD, Math.floor((theirs.h - 4) / aspect), Math.floor(theirs.w / 3.2));
  const placed = {
    oppLands: row("oppLands"),
    oppCreatures: row("oppCreatures"),
    myCreatures: row("myCreatures"),
    myLands: row("myLands"),
  };
  const lands = [...placed.oppLands.placed, ...placed.myLands.placed].map((land) => land.cardW);
  const each = <T>(of: (name: RowName) => T) =>
    Object.fromEntries((Object.keys(placed) as RowName[]).map((name) => [name, of(name)])) as Record<RowName, T>;
  return {
    form,
    face,
    aspect,
    font: Math.round(u),
    zones,
    slots: frame.slots,
    stripColumns: frame.stripColumns,
    rows: each((name) => placed[name].placed),
    squeezed: each((name) => placed[name].squeezed),
    lift,
    hand: strip(input.hand, mine, handW, aspect, 1.04),
    oppOpen,
    oppKnown: oppOpen ? 0 : known,
    oppHand: oppOpen
      ? strip(input.oppHand, theirs, openW, aspect, 1.04)
      : known
        ? knownStrip(input.oppHand, known, theirs, letters, Math.min(...lands))
        : strip(input.oppHand, theirs, backW, WHOLE_ASPECT, 0.8),
  };
}
