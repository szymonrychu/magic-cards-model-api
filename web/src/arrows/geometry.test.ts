import { describe, expect, it } from "vitest";
import { box, drawArrow, planArrow, planFree, type Table, type Plan, aimedAt, SNAP } from "./geometry";
import type { Kind } from "./specs";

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

type Point = [number, number];
const points = (text: string) => text.split(" ").map((p) => p.split(",").map(Number) as Point);
const apart = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/** What is wrong where the drawn shaft meets the drawn head, and above the tip
 * of a steep upward arrow, where a hook would show. */
function faults(plan: Plan, kind: Kind, broken: boolean, thin: number, p: number, phone: boolean): string[] {
  const drawn = drawArrow({ id: "a", kind, broken, thin, from: "a", to: "b" }, plan, p, phone);
  const spine = [...drawn.matchAll(/<polygon points="([^"]+)" fill="url/g)].flatMap((m) => {
    const q = points(m[1]);
    return q.slice(0, q.length / 2).map((l, i): Point => [(l[0] + q[q.length - 1 - i][0]) / 2, (l[1] + q[q.length - 1 - i][1]) / 2]);
  });
  const [tip, ...rest] = points(drawn.match(/<polygon points="([^"]+)" fill="none"/)![1]);
  const hl = plan.hl;
  const end = spine.at(-1);
  if (!end) return apart(plan.g.a, tip) > 1.2 * hl ? ["no shaft"] : [];
  const mid = rest.reduce((s, q): Point => [s[0] + q[0] / rest.length, s[1] + q[1] / rest.length], [0, 0]);
  const dir: Point = [(tip[0] - mid[0]) / apart(tip, mid), (tip[1] - mid[1]) / apart(tip, mid)];
  const off = (q: Point) => Math.abs((q[0] - tip[0]) * dir[1] - (q[1] - tip[1]) * dir[0]);
  const notch = rest.reduce((a, b) => (off(b) < off(a) ? b : a));
  const before = [...spine].reverse().find((q) => apart(q, end) >= 0.25 * hl) ?? spine[0];
  const turn = (Math.acos(Math.min(1, ((end[0] - before[0]) * dir[0] + (end[1] - before[1]) * dir[1]) / (apart(end, before) || 1))) * 180) / Math.PI;
  const out: string[] = [];
  if (apart(end, notch) > 0.25 * hl) out.push(`gap ${(apart(end, notch) / hl).toFixed(2)}`);
  if (apart(end, before) > 0 && turn > 20) out.push(`turn ${turn.toFixed(0)}`);
  const [ax, ay] = plan.g.a;
  if (p === 1 && ay - tip[1] > Math.abs(tip[0] - ax)) {
    const above = tip[1] - Math.min(...spine.map((q) => q[1]));
    if (above > 0.25 * hl) out.push(`hook ${(above / hl).toFixed(2)}`);
  }
  return out;
}

describe("an arrow's head", () => {
  it("sits on the end of its shaft, without a hook, on random boards", () => {
    let seed = 7;
    const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const kinds: Kind[] = ["mine", "theirs", "block", "attack", "buddy"];
    const bad: string[] = [];
    for (const [W, H] of [[390, 844], [844, 390], [1024, 768], [1440, 900], [2560, 1440]]) {
      const phone = Math.min(W, H) < 500;
      for (let k = 0; k < 40; k++) {
        const h = H * (0.1 + 0.1 * random());
        const somewhere = () => box(random() * (W - h * 0.72), random() * (H - h), h * 0.72, h);
        const from = somewhere();
        const to = somewhere();
        const at: Point = [random() * W, random() * H];
        const table: Table = { W, H, phone, keep: [], never: [], taken: [] };
        const kind = kinds[k % kinds.length];
        const plans = [planFree(from, at, table)];
        const drawn: Kind[] = ["mine"];
        if (Math.hypot(from.l - to.l, from.t - to.t) > h * 1.3) {
          plans.push(planArrow({ kind, from, to, i: 0, n: 1, j: 0, m: 1 }, table));
          drawn.push(kind);
        }
        // a blocker just under its attacker, the shortest arrows of all
        const near = box(from.l + h * (random() - 0.5), from.t - h * (1.05 + 0.25 * random()), h * 0.72, h);
        if (near.t > 0) {
          plans.push(planArrow({ kind: "block", side: "face", from, to: near, i: 0, n: 1, j: 0, m: 1 }, table));
          drawn.push("block");
        }
        plans.forEach((plan, free) => {
          for (const p of [1, 0.55]) {
            for (const text of faults(plan, drawn[free], k % 7 === 0, k % 3 ? 1 : 0.67, p, phone)) {
              bad.push(`${W}x${H} #${k} ${drawn[free]}${free ? "" : " free"} p=${p}: ${text}`);
            }
          }
        });
      }
    }
    expect(bad.length, bad.slice(0, 20).join("\n")).toBe(0);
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
