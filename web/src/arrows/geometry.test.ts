import { describe, expect, it } from "vitest";
import { box, drawArrow, planArrow, type Table, aimedAt, SNAP } from "./geometry";

describe("an arrow's landing", () => {
  it("leaves its source's edge and lands on its target, apart from its sibling", () => {
    const table: Table = { W: 1280, H: 720, phone: false, keep: [], never: [], taken: [] };
    const from = box(200, 500, 80, 110);
    const to = box(700, 150, 80, 110);
    const tips = [0, 1].map((i) => {
      const plan = planArrow({ kind: "block", from, to, i, n: 2, j: 0, m: 1 }, table);
      table.taken.push([...plan.tip, plan.hl]);
      const [x, y] = plan.g.a;
      expect(x === from.l || x === from.r || y === from.t || y === from.b).toBe(true);
      expect(plan.tip[0]).toBeGreaterThanOrEqual(to.l);
      expect(plan.tip[0]).toBeLessThanOrEqual(to.r);
      expect(plan.tip[1]).toBeGreaterThanOrEqual(to.t);
      expect(plan.tip[1]).toBeLessThanOrEqual(to.b);
      return plan.tip;
    });
    expect(Math.hypot(tips[0][0] - tips[1][0], tips[0][1] - tips[1][1])).toBeGreaterThan(10);
  });

  it("many attackers on the right reach a target on the left without leaving the board", () => {
    const table: Table = { W: 1280, H: 720, phone: false, keep: [], never: [], taken: [] };
    const to = box(300, 520, 80, 110);
    for (let i = 0; i < 8; i++) {
      const from = box(560 + i * 90, 160, 80, 110);
      const plan = planArrow({ kind: "attack", from, to, i, n: 8, j: 0, m: 1 }, table);
      table.taken.push([...plan.tip, plan.hl]);
      const drawn = drawArrow({ id: "a", kind: "attack", from: "a", to: "b" }, plan, 1, false);
      const xs = [...drawn.matchAll(/(-?[\d.]+),(-?[\d.]+)/g)].map((m) => Number(m[1]));
      expect(Math.min(...xs)).toBeGreaterThanOrEqual(0);
      expect(Math.max(...xs)).toBeLessThanOrEqual(1280);
    }
  });
});

describe("aiming", () => {
  const legal = [
    { id: "a", box: box(0, 0, 50, 70) },
    { id: "b", box: box(30, 0, 50, 70) },
  ];
  it("lights the legal card under the pointer, the nearest only over a gap", () => {
    // on the strip of b that shows, though the middle of a is nearer
    expect(aimedAt(legal, "b", [31, 35], 18)?.id).toBe("b");
    expect(aimedAt(legal, null, [-5, 35], SNAP)?.id).toBe("a");
    expect(aimedAt(legal, null, [-15, 35], SNAP)).toBeNull();
    expect(aimedAt(legal, "other", [31, 35], 18)).toBeNull();
  });
});
