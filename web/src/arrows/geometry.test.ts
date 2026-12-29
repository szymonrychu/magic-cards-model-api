import { describe, expect, it } from "vitest";
import { box, planArrow, type Table } from "./geometry";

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
});
