import { describe, expect, it } from "vitest";
import { computeLayout, layoutForm, MAX_CARD, MIN_DESK_CARD, MIN_PHONE_CARD, type LayoutInput, type Placed, type Rect, type Slot } from "./layout";

const SIZES: [number, number][] = [
  [390, 844], [844, 390], [768, 1024], [1024, 768], [884, 1104], [1280, 720], [1440, 900], [841, 701], [600, 600], [1920, 1080], [2560, 1440], [5120, 2880],
  [382, 580], [594, 368], [669, 867], [951, 585],
];

const slot = (tapped = false, under = 0): Slot => ({ tapped, under: Array(under).fill(false), pile: false });
const many = (n: number, tapped = 0) => Array.from({ length: n }, (_, i) => slot(i < tapped));

const crowded = (width: number, height: number): LayoutInput => ({
  width,
  height,
  rows: { oppLands: many(8, 3), oppCreatures: many(8, 1), myCreatures: [...many(7, 2), slot(false, 2)], myLands: many(8, 4) },
  hand: 7,
  oppHand: 6,
});

const inside = (r: Rect, w: number, h: number) => r.x >= 0 && r.y >= 0 && r.x + r.w <= w && r.y + r.h <= h;
const overlap = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe("layout", () => {
  it("chooses the form by the box alone", () => {
    expect(layoutForm(382, 580)).toBe("phone-portrait");
    expect(layoutForm(594, 368)).toBe("phone-landscape");
    expect(layoutForm(669, 867)).toBe("desk-portrait");
    expect(layoutForm(951, 585)).toBe("desk-landscape");
    expect(layoutForm(900, 1000)).toBe("desk-landscape");
  });

  it.each(SIZES)("keeps whole-pixel zones apart and inside %ix%i", (width, height) => {
    const layout = computeLayout(crowded(width, height));
    const zones = Object.entries(layout.zones).filter((z): z is [string, Rect] => !!z[1]);
    for (const [name, r] of zones) {
      expect(Object.values(r).every(Number.isInteger), name).toBe(true);
      expect(inside(r, width, height), name).toBe(true);
      expect(r.w > 0 && r.h > 0, name).toBe(true);
    }
    zones.forEach(([a, r], i) => {
      for (const [b, s] of zones.slice(i + 1)) expect(overlap(r, s), `${a} and ${b}`).toBe(false);
    });
  });

  it.each(SIZES)("fits every card of a crowded board into its row at %ix%i", (width, height) => {
    const layout = computeLayout(crowded(width, height));
    for (const [name, placed] of Object.entries(layout.rows) as [keyof typeof layout.rows, Placed[]][]) {
      const zone = layout.zones[name]!;
      for (const p of placed) {
        expect(p.cardW).toBeLessThanOrEqual(MAX_CARD);
        expect(inside(p, zone.w, zone.h), `${name} ${JSON.stringify(p)} in ${zone.w}x${zone.h}`).toBe(true);
      }
    }
  });

  it.each(SIZES)("gives their known cards apart and readable places, the rest after, at %ix%i", (width, height) => {
    for (const known of [3, 7]) {
      const layout = computeLayout({ ...crowded(width, height), oppHand: 7, oppKnown: known });
      const zone = layout.zones.oppHand!;
      const tiles = layout.oppHand.slice(0, known);
      expect(layout.oppHand).toHaveLength(7);
      expect(layout.oppKnown).toBe(known);
      for (const r of layout.oppHand) expect(inside(r, zone.w, zone.h), `${JSON.stringify(r)} in ${zone.w}x${zone.h}`).toBe(true);
      for (const [i, r] of tiles.entries()) {
        expect(r.w).toBeGreaterThanOrEqual(46);
        for (const other of layout.oppHand.slice(i + 1)) expect(overlap(r, other)).toBe(false);
      }
    }
  });

  it.each(SIZES)("keeps a known card the shape of a card, no wider than a land, at %ix%i", (width, height) => {
    for (const known of [1, 3, 7]) {
      const layout = computeLayout({ ...crowded(width, height), oppHand: 7, oppKnown: known });
      // under 46 px a name cannot be read, however small the lands are
      const land = Math.max(46, ...[...layout.rows.oppLands, ...layout.rows.myLands].map((p) => p.cardW));
      for (const r of layout.oppHand.slice(0, known)) {
        expect(r.w).toBeLessThanOrEqual(land);
        expect(r.w).toBeLessThanOrEqual(r.h * 1.7);
        // a sideways phone has no height to spare
        if (layout.form !== "phone-landscape") expect(r.h).toBeGreaterThanOrEqual(r.w);
      }
    }
  });

  it("never moves a zone for the cards in it", () => {
    for (const [width, height] of SIZES) {
      const empty = computeLayout({ width, height, rows: { oppLands: [], oppCreatures: [], myCreatures: [], myLands: [] }, hand: 0, oppHand: 0 });
      expect(computeLayout(crowded(width, height)).zones).toEqual(empty.zones);
    }
  });

  it("overlaps tapped cards before it shrinks them", () => {
    const at = (tapped: number) =>
      computeLayout({ ...crowded(1280, 720), rows: { ...crowded(1280, 720).rows, myCreatures: many(10, tapped) } }).rows.myCreatures;
    const full = at(9);
    expect(full[0].cardW).toBeGreaterThanOrEqual(at(0)[0].cardW);
    expect(full[1].x).toBeLessThan(full[0].x + full[0].w);
  });

  it("keeps phone cards at 44 px by overlapping the whole row", () => {
    const input = crowded(382, 580);
    const row = computeLayout({ ...input, rows: { ...input.rows, myLands: many(14) } }).rows.myLands;
    expect(row[0].cardW).toBe(MIN_PHONE_CARD);
    expect(row[1].x).toBeLessThan(row[0].x + row[0].w);
  });

  it("breaks a phone's creatures into two lines when one would make them small", () => {
    const row = computeLayout(crowded(390, 844)).rows.myCreatures;
    expect(new Set(row.map((p) => Math.round((p.y + p.h / 2) / 10))).size).toBe(2);
    expect(row[0].cardW).toBeGreaterThan(MIN_PHONE_CARD);
  });

  it("stops growing cards at 300 px", () => {
    const layout = computeLayout({ ...crowded(5120, 2880), rows: { oppLands: [], oppCreatures: [], myCreatures: many(1), myLands: [] }, hand: 1 });
    expect(layout.rows.myCreatures[0].cardW).toBe(MAX_CARD);
    expect(layout.hand[0].w).toBeLessThanOrEqual(MAX_CARD);
  });

  it.each([[841, 701], [700, 700], [600, 600], [500, 500]])("keeps usable steps in a nearly square %ix%i box", (width, height) => {
    const layout = computeLayout(crowded(width, height));
    const { strip, turn, phase } = layout.zones;
    expect(strip!.w / layout.stripColumns).toBeGreaterThanOrEqual(28);
    expect(overlap(turn!, phase!)).toBe(false);
  });

  it("overlaps upright cards before it shrinks them below 60 px on desktop", () => {
    const input = crowded(1024, 768);
    const row = computeLayout({ ...input, rows: { ...input.rows, myCreatures: many(18) } }).rows.myCreatures;
    expect(row[0].cardW).toBeGreaterThanOrEqual(MIN_DESK_CARD);
    expect(row[0].visible).toBeLessThan(row[0].w);
  });

  it.each(SIZES)("overlaps only a full row, and then uses its whole width, at %ix%i", (width, height) => {
    for (const count of [6, 8, 10, 12, 14]) {
      const input = crowded(width, height);
      const rows = { ...input.rows, oppLands: many(count, 3), myCreatures: many(count, 2) };
      const layout = computeLayout({ ...input, rows });
      for (const [name, placed] of Object.entries(layout.rows) as [keyof typeof layout.rows, Placed[]][]) {
        const byHeight = new Map<number, Placed[]>();
        for (const p of placed) byHeight.set(Math.round((p.y + p.h / 2) / 8), [...(byHeight.get(Math.round((p.y + p.h / 2) / 8)) ?? []), p]);
        const lines = [...byHeight.values()];
        for (const line of lines) {
          if (!line.some((p, i) => i > 0 && p.x < line[i - 1].x + line[i - 1].w)) continue;
          const used = line[line.length - 1].x + line[line.length - 1].w - line[0].x;
          expect(used, `${name} of ${count}`).toBeGreaterThanOrEqual(layout.zones[name]!.w - 6);
        }
      }
    }
  });

  it.each([[360, 640], [390, 844], [841, 701]])("keeps a very full row inside and its held cards clear at %ix%i", (width, height) => {
    for (const count of [14, 17, 20, 24]) {
      const creatures = many(count).map((s, i) => ({ ...s, tapped: i === count - 3 || i === 2, open: i === 2 || i === 5 }));
      const input = crowded(width, height);
      const layout = computeLayout({ ...input, rows: { ...input.rows, myCreatures: creatures } });
      const row = layout.rows.myCreatures;
      for (const p of row) expect(inside(p, layout.zones.myCreatures!.w, layout.zones.myCreatures!.h), `${count}`).toBe(true);
      for (const i of [2, 5]) expect(row[i].visible, `${count} card ${i}`).toBeUndefined();
    }
  });

  it("keeps clear of the safe areas", () => {
    const layout = computeLayout({ ...crowded(390, 844), safe: { top: 47, bottom: 34 } });
    for (const r of Object.values(layout.zones)) if (r) expect(r.y >= 47 && r.y + r.h <= 844 - 34).toBe(true);
  });
});
