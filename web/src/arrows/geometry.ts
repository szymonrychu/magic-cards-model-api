/** An arrow as an arc over the table, projected and drawn as a solid ribbon.
 * Ported from the approved schematic (schematic-battlefield-v2). Pure. */
import type { Kind } from "./specs";

export interface Box {
  l: number;
  t: number;
  w: number;
  h: number;
  r: number;
  b: number;
}

export const box = (l: number, t: number, w: number, h: number): Box => ({ l, t, w, h, r: l + w, b: t + h });

type Point = [number, number];

interface Curve {
  a: Point;
  b: Point;
  n: Point;
  bend: number;
  z: number;
  D: number;
  W: number;
  H: number;
}

export interface Plan {
  g: Curve;
  hl: number;
  tip: Point;
  cost: number;
}

/** dark: underside, mid: body, lite: the lit end */
const STYLE: Record<Kind | "broken", { dark: string; mid: string; lite: string }> = {
  mine: { dark: "#0b2f66", mid: "#1e7fe0", lite: "#a6ecff" },
  theirs: { dark: "#560c06", mid: "#d93a1c", lite: "#ffb487" },
  block: { dark: "#5a3c00", mid: "#d99a0b", lite: "#fff09a" },
  attack: { dark: "#2e0f4f", mid: "#8b3fd1", lite: "#e6c2ff" },
  buddy: { dark: "#5b4c22", mid: "#b89b4e", lite: "#efe2b4" },
  broken: { dark: "#33373a", mid: "#7d848a", lite: "#c3c9ce" },
};

/** Head outlines, [behind the tip, sideways] in head lengths: shape tells the kinds apart too. */
const HEAD: Record<Kind, Point[]> = {
  mine: [[0, 0], [1, 0.56], [0.76, 0], [1, -0.56]],
  theirs: [[0, 0], [1.08, 0.66], [0.7, 0.2], [0.62, 0], [0.7, -0.2], [1.08, -0.66]],
  block: [[0, 0], [0.46, 0.6], [1, 0.6], [0.84, 0], [1, -0.6], [0.46, -0.6]],
  attack: [[0, 0], [0.66, 0.54], [0.56, 0.12], [1.12, 0.54], [0.9, 0], [1.12, -0.54], [0.56, -0.12], [0.66, -0.54]],
  buddy: [[0, 0], [0.5, 0.34], [1, 0], [0.5, -0.34]],
};

const rnd = (v: number) => Math.round(v * 10) / 10;
const pts = (a: Point[]) => a.map((p) => `${rnd(p[0])},${rnd(p[1])}`).join(" ");
const clamp = (v: number, low: number, high: number) => Math.max(low, Math.min(high, v));

/** Convex polygon against an upright box, by separating axes. */
function hits(poly: Point[], b: Box): boolean {
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const [x, y] of poly) {
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    y0 = Math.min(y0, y);
    y1 = Math.max(y1, y);
  }
  if (x1 <= b.l || x0 >= b.r || y1 <= b.t || y0 >= b.b) return false;
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i];
    const q = poly[(i + 1) % poly.length];
    const nx = q[1] - p[1];
    const ny = p[0] - q[0];
    let a0 = Infinity, a1 = -Infinity, b0 = Infinity, b1 = -Infinity;
    for (const v of poly) {
      const d = v[0] * nx + v[1] * ny;
      a0 = Math.min(a0, d);
      a1 = Math.max(a1, d);
    }
    for (const v of [[b.l, b.t], [b.r, b.t], [b.r, b.b], [b.l, b.b]]) {
      const d = v[0] * nx + v[1] * ny;
      b0 = Math.min(b0, d);
      b1 = Math.max(b1, d);
    }
    if (a1 <= b0 || b1 <= a0) return false;
  }
  return true;
}

/** Height shows as a move up the screen: too much of it and an arrow that
 * climbs passes its target and hooks back, the more so above the middle of the
 * screen, where perspective adds to it. One that runs level keeps its arch. */
function height(g: Curve): number {
  const rise = g.a[1] - g.b[1];
  if (rise <= 0) return g.z;
  const climbing = (rise * 0.6) / (2.95 + (3.93 * Math.max(0, g.H / 2 - g.b[1])) / g.D);
  const level = (Math.abs(g.b[0] - g.a[0]) - 2 * rise) * 0.34;
  return Math.min(g.z, Math.max(climbing, level));
}

/** The point at t. The height is nought at both ends, so both land exactly. */
function arc(g: Curve, t: number) {
  const s = Math.sin(Math.PI * t);
  const high = height(g);
  const z = high * Math.sin(Math.PI * Math.pow(t, 1.25));
  const x = g.a[0] + (g.b[0] - g.a[0]) * t + g.n[0] * g.bend * s;
  const y = g.a[1] + (g.b[1] - g.a[1]) * t + g.n[1] * g.bend * s;
  const k = g.D / (g.D - z);
  return { x: g.W / 2 + (x - g.W / 2) * k, y: g.H / 2 + (y - g.H / 2) * k - z * 0.75 * k, k, z, gx: x, gy: y };
}

/** How far behind the tip the ribbon ends, in head lengths: just inside each head. */
const CUT: Record<Kind, number> = { mine: 0.72, theirs: 0.6, block: 0.8, attack: 0.72, buddy: 0.76 };

/** The head of an arrow grown to p, and where the ribbon ends under it. The head
 * points from that end to the tip, so the two can not come apart. */
function headAt(g: Curve, p: number, kind: Kind, hl: number) {
  const e = arc(g, p);
  const cut = hl * CUT[kind];
  const far = (t: number) => {
    const m = arc(g, t);
    return Math.hypot(m.x - e.x, m.y - e.y);
  };
  // back from the tip until the head's depth is reached, then close in on it
  let near = p, dn = 0, te = p, df = 0;
  for (let step = 0.02; te > 0 && df < cut; step *= 1.6) {
    [near, dn, te] = [te, df, Math.max(0, te - step)];
    df = far(te);
  }
  // an arrow shorter than its head's depth has no ribbon, and aims straight
  if (df < cut) te = 0;
  for (let i = 0; i < 3 && te > 0; i++) {
    const t = near + ((te - near) * (cut - dn)) / (df - dn);
    const d = far(t);
    if (d < cut) [near, dn] = [t, d];
    else [te, df] = [t, d];
    if (i === 2 || Math.abs(d - cut) < 0.3) {
      te = t;
      break;
    }
  }
  const f = arc(g, te);
  const len = Math.hypot(e.x - f.x, e.y - f.y) || 1;
  const dx = (e.x - f.x) / len;
  const dy = (e.y - f.y) / len;
  const poly = HEAD[kind].map(([b, s]): Point => [e.x - dx * b * hl - dy * s * hl, e.y - dy * b * hl + dx * s * hl]);
  return { tip: [e.x, e.y] as Point, poly, dir: [dx, dy] as Point, te };
}

/** The triangle around a head, used to keep it off names and numbers. */
function hull(head: ReturnType<typeof headAt>, kind: Kind, hl: number): Point[] {
  const back = Math.max(...HEAD[kind].map((p) => p[0]));
  const side = Math.max(...HEAD[kind].map((p) => p[1]));
  const [x, y] = head.tip;
  const [dx, dy] = head.dir;
  const p = (b: number, s: number): Point => [x - dx * b * hl - dy * s * hl, y - dy * b * hl + dx * s * hl];
  return [p(0, 0), p(back, side), p(back, -side)];
}

export interface Request {
  kind: Kind;
  from: Box;
  to: Box;
  /** Leave from a side edge (a stack row) or the edge facing the other side. */
  side?: "left" | "right" | "face";
  /** Index and count among the arrows ending on the same target, and leaving the same source. */
  i: number;
  n: number;
  j: number;
  m: number;
  /** Where on the target the tip likes to land, as fractions of it. */
  prefer?: Point;
  /** Crowding: a thinner ribbon at its own height. */
  thin?: number;
  lift?: number;
  /** Land on the border of the target (a player's panel, a zone's button). */
  edge?: boolean;
}

export interface Table {
  W: number;
  H: number;
  phone: boolean;
  /** Text the heads stay off. */
  keep: Box[];
  /** Life totals and counts: no part of an arrow lies over them. */
  never: Box[];
  /** Tips already placed: x, y, radius. */
  taken: [number, number, number][];
}

/** Where the arrow leaves its source: on its edge, towards the target. */
function edgePoint(A: Box, to: Point, side: Request["side"], j: number, m: number): Point {
  const cx = A.l + A.w / 2;
  const cy = A.t + A.h / 2;
  const off = m > 1 ? (j - (m - 1) / 2) / m : 0;
  if (side === "left" || side === "right") return [side === "left" ? A.l : A.r, cy + off * A.h * 0.8];
  if (side === "face") return [clamp(cx + clamp((to[0] - cx) / 600, -0.35, 0.35) * A.w, A.l, A.r), to[1] > cy ? A.b : A.t];
  const dx = to[0] - cx;
  const dy = to[1] - cy;
  const k = Math.min(Math.abs(dx) ? A.w / 2 / Math.abs(dx) : Infinity, Math.abs(dy) ? A.h / 2 / Math.abs(dy) : Infinity);
  if (!Number.isFinite(k)) return [cx, cy];
  const p: Point = [cx + dx * k, cy + dy * k];
  if (Math.abs(p[1] - A.t) < 0.5 || Math.abs(p[1] - A.b) < 0.5) p[0] = clamp(p[0] + off * A.w * 0.5, A.l, A.r);
  else p[1] = clamp(p[1] + off * A.h * 0.5, A.t, A.b);
  return p;
}

const PLACES = [0.5, 0.62, 0.38, 0.74, 0.26, 0.85, 0.15, 0.93, 0.07, 0.56, 0.44, 0.68, 0.32, 0.8, 0.2];
const BENDS = [0, 1, -1, 2.2, -2.2];
/** Tried as well when nothing else keeps clear of life and counts. */
const WIDE_BENDS = [4, -4, 6.5, -6.5, 10, -10, 15, -15];
const OVER_TEXT = 100_000;
const CROOKED = 5_000;
/** The most a curve turns between two of the 24 pieces it is judged by. */
const SHARPEST = 0.8;

/** Whether the segment from p to q passes through the box. */
function crosses(p: Point, q: Point, l: number, t: number, r: number, b: number): boolean {
  let from = 0;
  let to = 1;
  for (const [start, delta, low, high] of [[p[0], q[0] - p[0], l, r], [p[1], q[1] - p[1], t, b]]) {
    if (delta === 0) {
      if (start < low || start > high) return false;
      continue;
    }
    const u = (low - start) / delta;
    const v = (high - start) / delta;
    from = Math.max(from, Math.min(u, v));
    to = Math.min(to, Math.max(u, v));
    if (from > to) return false;
  }
  return true;
}

/** The ribbon's width at the target end. */
const ribbon = (kind: Kind, hl: number, phone: boolean) => Math.max(phone ? 4.5 : 0, hl * (kind === "block" ? 0.4 : 0.43));
/** How thick it is: the side walls under it. */
const thickness = (width: number) => Math.min(6, Math.max(1.2, width * 0.34));

/** Whether the ribbon or the head of this curve would lie over a life total or a count. */
function overText(g: Curve, kind: Kind, hl: number, thin: number, never: Box[], phone: boolean): boolean {
  if (!never.length) return false;
  const width = ribbon(kind, hl, phone) * thin;
  const depth = thickness(width);
  const head = headAt(g, 1, kind, hl);
  const hp = head.poly;
  if (never.some((b) => hits(hp, b) || hits(hp.map(([x, y]): Point => [x, y + depth]), b))) return true;
  let last: Point = g.a;
  for (let i = 1; i <= 40; i++) {
    const t = i / 40;
    const m = arc(g, t);
    const now: Point = [m.x, m.y];
    // the head has been judged by its own shape
    if (Math.hypot(m.x - head.tip[0], m.y - head.tip[1]) < hl * 0.7) break;
    const half = (width * (0.36 + 0.64 * t) * m.k) / 2 + 1;
    if (never.some((b) => crosses(last, now, b.l - half, b.t - half - depth, b.r + half, b.b + half))) return true;
    last = now;
  }
  return false;
}

/** Points along the border of a box, a hair inside it. */
function border(B: Box): Point[] {
  return PLACES.flatMap((f): Point[] => [
    [B.l + B.w * f, B.t + 0.5],
    [B.l + B.w * f, B.b - 0.5],
    [B.l + 0.5, B.t + B.h * f],
    [B.r - 0.5, B.t + B.h * f],
  ]);
}

/** Whether the drawn curve leaves the board, or turns on itself instead of
 * running in one sweep. */
function crooked(g: Curve): boolean {
  let last: Point = g.a;
  let way: number | null = null;
  for (let i = 1; i <= 24; i++) {
    const m = arc(g, i / 24);
    if (m.x < 0 || m.x > g.W || m.y > g.H) return true;
    const length = Math.hypot(m.x - last[0], m.y - last[1]);
    if (length < 1) continue;
    const heading = Math.atan2(m.y - last[1], m.x - last[0]);
    if (way !== null && Math.abs(Math.atan2(Math.sin(heading - way), Math.cos(heading - way))) > SHARPEST) return true;
    way = heading;
    last = [m.x, m.y];
  }
  return false;
}

/** Choose where to land: inside the target (or on its border), the head clear of
 * names and numbers, fanned beside its siblings, and nothing over life or counts. */
export function planArrow(q: Request, table: Table): Plan {
  const { W, H, never, taken, phone } = table;
  const { from: A, to, kind, i, n } = q;
  // a border is met from just outside, so that the head stays off the number in it
  const B = q.edge ? { l: to.l - 1.5, t: to.t - 1.5, r: to.r + 1.5, b: to.b + 1.5, w: to.w + 3, h: to.h + 3 } : to;
  // what is aimed at may be written on: its own box is no obstacle to the tip
  const keep = q.edge ? table.keep.filter((b) => b.r <= B.l || b.l >= B.r || b.b <= B.t || b.t >= B.b) : table.keep;
  const small = Math.min(B.w, B.h);
  const base = clamp(small * 0.27, phone ? 10.5 : 12, Math.max(phone ? 13.5 : 15, Math.min(W, H) * 0.024));
  const centre: Point = [B.l + B.w / 2, B.t + B.h / 2];
  const spread = n > 1 ? i - (n - 1) / 2 : 0;
  // on a border: the point of it nearest to the source
  const pref: Point = q.edge
    ? [clamp(A.l + A.w / 2, B.l, B.r), clamp(A.t + A.h / 2, B.t, B.b)]
    : q.prefer
      ? [B.l + B.w * q.prefer[0], B.t + B.h * q.prefer[1]]
      : [B.l + B.w * clamp(0.56 + spread * (n > 2 ? 0.3 : 0.34), 0.1, 0.92), B.t + B.h * 0.48];
  const places: Point[] = q.edge ? border(B) : PLACES.flatMap((fx) => PLACES.map((fy): Point => [B.l + B.w * fx, B.t + B.h * fy]));
  const aim = q.edge ? pref : centre;
  let best: Plan | null = null;
  const search = (sc: number, bends: number[], sweep: number) => {
    const hl = base * sc * (kind === "buddy" ? 0.8 : 1);
    const a = edgePoint(A, aim, q.side, q.j, q.m);
    const dist = Math.hypot(aim[0] - a[0], aim[1] - a[1]);
    let nx = -(aim[1] - a[1]) / (dist || 1);
    let ny = (aim[0] - a[0]) / (dist || 1);
    // the bend is measured towards the left of the screen, or away from a row's right edge
    if (nx > 0 !== (q.side === "right")) [nx, ny] = [-nx, -ny];
    const steep = aim[1] - a[1] > Math.abs(aim[0] - a[0]) * 0.5;
    // a short arrow arches no higher than its length allows
    const low = Math.min(hl * 1.4, dist * 0.34);
    const z0 = clamp(dist * (steep ? 0.2 : 0.34), low, Math.max(low, Math.min(W, H) * 0.18)) * (q.lift ?? 1);
    const fan = spread * Math.max(hl * 1.7, dist * 0.09) * (nx < 0 ? -1 : 1);
    const bend0 = q.side === "left" || q.side === "right" ? Math.min(dist * 0.22, hl * 3) : n > 1 ? fan : dist * 0.07;
    for (const zk of q.lift ? [1, 0.8, 1.25, 0.15] : [1, 0.55, 1.5, 0.15]) {
      for (const bk of bends) {
        // a sideways sweep too large for its length folds back on itself
        const most = Math.max(hl * 2, dist * sweep);
        const g: Curve = { a, b: [0, 0], n: [nx, ny], bend: clamp(bend0 + bk * hl * 1.4, -most, most), z: z0 * zk, D: 2.4 * Math.max(W, H), W, H };
        for (const tip of places) {
          const d = Math.hypot(tip[0] - pref[0], tip[1] - pref[1]) / base;
          let cost = d * 14 + (zk === 1 ? 0 : q.lift ? 5 : zk === 1.5 ? 8 : zk === 0.55 ? 18 : 45) + Math.abs(bk) * 4 + (1 - sc) * 120;
          if (best && cost >= best.cost) continue;
          g.b = tip;
          const tri = hull(headAt(g, 1, kind, hl), kind, hl);
          for (const b of keep) if (hits(tri, b)) cost += 1000;
          for (const t of taken) if (Math.hypot(tip[0] - t[0], tip[1] - t[1]) < t[2]) cost += 300;
          if (tri.some((p) => p[0] < 2 || p[0] > W - 2 || p[1] < 2 || p[1] > H - 2)) cost += 1000;
          for (let tt = 0.08; tt < 0.9 && (!best || cost < best.cost); tt += 0.06) {
            const m = arc(g, tt);
            if (m.y < hl || m.x < hl || m.x > W - hl) cost += 30;
            if (keep.some((b) => m.x > b.l && m.x < b.r && m.y > b.t && m.y < b.b)) cost += 3;
            // an arrow that lands on a border comes from outside
            if (q.edge && m.x > B.l && m.x < B.r && m.y > B.t && m.y < B.b) cost += 200;
          }
          if (best && cost >= best.cost) continue;
          if (crooked(g)) cost += CROOKED;
          if (best && cost >= best.cost) continue;
          if (overText(g, kind, hl, q.thin ?? 1, never, phone)) cost += OVER_TEXT;
          if (!best || cost < best.cost) best = { cost, g: { ...g, b: [tip[0], tip[1]] }, hl, tip };
        }
      }
    }
  };
  for (const sc of [1, 0.82, 0.66, 0.54]) {
    search(sc, BENDS, 0.3);
    if (best!.cost < 300) break;
  }
  for (const sc of [0.82, 0.54]) {
    if (best!.cost < OVER_TEXT) break;
    search(sc, WIDE_BENDS, 0.9);
  }
  return best!;
}

/** To the pointer, where there is nothing to land on. */
export function planFree(from: Box, at: Point, table: Table): Plan {
  const { W, H, phone } = table;
  const a = edgePoint(from, at, undefined, 0, 1);
  const d = Math.hypot(at[0] - a[0], at[1] - a[1]);
  const hl = phone ? 12 : clamp(Math.min(W, H) * 0.02, 15, 30);
  const g: Curve = {
    a,
    b: at,
    n: [-(at[1] - a[1]) / (d || 1), (at[0] - a[0]) / (d || 1)],
    bend: d * 0.05,
    // not much longer than its head, it lies flat
    z: Math.min(d * 0.34 * Math.min(1, (d / (4 * hl)) ** 2), Math.max(hl, Math.min(W, H) * 0.2)),
    D: 2.4 * Math.max(W, H),
    W,
    H,
  };
  return { g, hl, tip: at, cost: 0 };
}

export interface Drawing {
  id: string;
  kind: Kind;
  broken?: boolean;
  from: string;
  to: string;
  thin?: number;
}

const escape = (text: string) => text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

/** The SVG of one arrow grown to p, 0 to 1. */
export function drawArrow(q: Drawing, plan: Plan, p: number, phone: boolean): string {
  const { g, hl } = plan;
  const { kind } = q;
  const c = STYLE[q.broken ? "broken" : kind];
  const quiet = kind === "buddy";
  const head = headAt(g, p, kind, hl);
  const { te } = head;
  const N = 36;
  const W0 = (quiet ? hl * 0.22 : ribbon(kind, hl, phone)) * (q.thin ?? 1);
  const L: Point[] = [], R: Point[] = [], M: Point[] = [], shadow: Point[] = [];
  const info: { x: number; y: number; dx: number; dy: number; wd: number }[] = [];
  // the last of the ribbon eases onto the head's axis, so it goes in straight however the curve bends
  const [ux, uy] = head.dir;
  const end = arc(g, te);
  const spine = Array.from({ length: N + 1 }, (_, i) => {
    const m = arc(g, (te * i) / N);
    const near = clamp(1 - Math.hypot(m.x - end.x, m.y - end.y) / (hl * 2), 0, 1);
    const w = near * near * (3 - 2 * near) * Math.min(1, (3 * i) / N);
    const off = (m.x - head.tip[0]) * uy - (m.y - head.tip[1]) * ux;
    return { ...m, x: m.x - w * off * uy, y: m.y + w * off * ux };
  });
  for (let i = 0; i <= N; i++) {
    const m = spine[i];
    const m1 = spine[Math.max(0, i - 1)];
    const m2 = spine[Math.min(N, i + 1)];
    const len = Math.hypot(m2.x - m1.x, m2.y - m1.y) || 1;
    // the last edge lies square to the head
    const dx = i === N ? ux : (m2.x - m1.x) / len;
    const dy = i === N ? uy : (m2.y - m1.y) / len;
    const wd = (W0 * (0.36 + (0.64 * i) / N) * m.k) / 2;
    L.push([m.x - dy * wd, m.y + dx * wd]);
    R.push([m.x + dy * wd, m.y - dx * wd]);
    M.push([m.x, m.y]);
    info.push({ x: m.x, y: m.y, dx, dy, wd });
    shadow.push([m.gx + m.z * 0.22, m.gy + m.z * 0.3]);
  }
  const body = te ? L.concat(R.slice().reverse()) : [];
  const depth = quiet || q.broken ? 0 : thickness(W0);
  const gid = `g-${escape(q.id)}`;
  const hp = head.poly;
  const tip = hp[0];
  const notch: Point = [tip[0] - head.dir[0] * hl * 0.7, tip[1] - head.dir[1] * hl * 0.7];
  const half = Math.floor(hp.length / 2);
  // the head in two facets: the side facing the light (up and left) is brighter
  const f1 = hp.slice(0, half + 1).concat([notch]);
  const f2 = [tip, notch].concat(hp.slice(half));
  const lit1 = -head.dir[1] * -0.5 + head.dir[0] * -0.8 < 0;
  const litL = L[N >> 1][1] + L[N >> 1][0] * 0.4 < R[N >> 1][1] + R[N >> 1][0] * 0.4;
  const lit = litL ? L : R;
  const line = (points: Point[], stroke: string, width: number, more = "") =>
    `<polyline points="${pts(points)}" fill="none" stroke="${stroke}" stroke-width="${rnd(width)}" ${more}/>`;
  let deco = "";
  if (!q.broken && kind === "theirs") {
    // chevrons running to the target
    let run = 0;
    for (let i = 1; i < N - 1; i++) {
      const a = info[i];
      run += Math.hypot(a.x - info[i - 1].x, a.y - info[i - 1].y);
      if (run <= W0 * 1.5) continue;
      run = 0;
      const s = a.wd * 0.78;
      const px = -a.dy;
      const py = a.dx;
      deco += line(
        [[a.x + px * s - a.dx * s, a.y + py * s - a.dy * s], [a.x, a.y], [a.x - px * s - a.dx * s, a.y - py * s - a.dy * s]],
        "#ffe3cf",
        Math.max(0.9, W0 * 0.18),
        'stroke-opacity=".7"',
      );
    }
  }
  if (!q.broken && kind === "block") {
    deco = line(M.slice(2), "#2b1c00", Math.max(1.8, W0 * 0.32), 'stroke-linecap="round"') + line(M.slice(2), "#fffdf0", Math.max(0.7, W0 * 0.13), 'stroke-opacity=".8" stroke-linecap="round"');
  }
  if (!q.broken && kind === "attack") {
    const w = Math.max(0.9, W0 * 0.18);
    deco = line(M, "#f4e6ff", w, `stroke-dasharray="${rnd(w)} ${rnd(W0 * 1.1)}" stroke-opacity=".65" stroke-linecap="round"`);
  }
  const down = (a: Point[]) => a.map(([x, y]): Point => [x, y + depth]);
  const sw = Math.max(0.8, hl * 0.05);
  const poly = (points: Point[], fill: string, more = "") => `<polygon points="${pts(points)}" fill="${fill}" ${more}/>`;
  let s =
    `<g class="ar ${kind}${q.broken ? " broken" : ""}" data-from="${escape(q.from)}" data-to="${escape(q.to)}" data-tail="${pts([g.a])}" data-tip="${pts([head.tip])}"${quiet ? ' style="opacity:.8"' : ""}>` +
    `<linearGradient id="${gid}" gradientUnits="userSpaceOnUse" x1="${rnd(g.a[0])}" y1="${rnd(g.a[1])}" x2="${rnd(tip[0])}" y2="${rnd(tip[1])}">` +
    `<stop offset="0" stop-color="${c.dark}"/><stop offset=".42" stop-color="${c.mid}"/><stop offset="1" stop-color="${c.lite}"/></linearGradient>`;
  // the shadow on the table
  s +=
    `<g opacity="${quiet ? 0.1 : 0.15}" class="ar-shadow">` +
    line(shadow, "#000", W0 * 0.9, 'stroke-linecap="round"') +
    poly(hp.map(([x, y]): Point => [x + hl * 0.14, y + hl * 0.22]), "#000") +
    "</g>";
  if (depth) {
    // the underside and the side walls give the ribbon its thickness
    s += poly(down(body), c.dark) + poly(down(hp), c.dark);
    for (const E of [L, R]) s += poly(E.concat(down(E).reverse()), c.dark);
  }
  if (q.broken) {
    // a broken ribbon: pieces with gaps between them
    // counted from the head, so that the last piece reaches it
    for (let to = (N + 1) % 5 || 5; to <= N + 1; to += 5) {
      const i = Math.max(0, to - 4);
      s += poly(L.slice(i, to).concat(R.slice(i, to).reverse()), `url(#${gid})`, `stroke="${c.dark}" stroke-width="${rnd(sw)}"`);
    }
  } else {
    s += poly(body, `url(#${gid})`) + poly(lit.concat(M.slice().reverse()), "#fff", 'opacity=".16"');
    s += line(lit, "#fff", sw, 'stroke-opacity=".75" stroke-linejoin="round"') + line(litL ? R : L, c.dark, sw, 'stroke-linejoin="round"');
  }
  s += deco + poly(f1, lit1 ? c.lite : c.mid) + poly(f2, lit1 ? c.mid : c.lite);
  s += poly(hp, "none", `stroke="${c.dark}" stroke-width="${rnd(Math.max(1, hl * 0.07))}" stroke-linejoin="round"`);
  s += line(lit1 ? hp.slice(0, 2) : [hp[hp.length - 1], hp[0]], "#fff", sw);
  // the collar where it leaves the source
  s += `<ellipse cx="${rnd(g.a[0])}" cy="${rnd(g.a[1])}" rx="${rnd(W0 * 0.34)}" ry="${rnd(W0 * 0.26)}" fill="${c.mid}" stroke="${c.lite}" stroke-width="${rnd(sw)}"/>`;
  return s + "</g>";
}

/** How far beside a target's edge a pointer still means it. */
export const SNAP = 12;

/** What the aiming arrow lights: the legal thing under the pointer, which is
 * what a tap there chooses. Only over a gap (`under` is null) the nearest one
 * within `near`; over anything else that takes a tap, nothing. */
export function aimedAt<T extends { id: string; box: Box }>(legal: T[], under: string | null, [x, y]: [number, number], near: number): T | null {
  if (under !== null) return legal.find((t) => t.id === under) ?? null;
  let hit: T | null = null;
  let best = near;
  for (const t of legal) {
    const r = t.box;
    const outside = Math.hypot(Math.max(r.l - x, 0, x - r.r), Math.max(r.t - y, 0, y - r.b));
    // of two as near, the one whose middle is nearer
    const score = outside + Math.hypot(x - r.l - r.w / 2, y - r.t - r.h / 2) / 10000;
    if (score < best) [hit, best] = [t, score];
  }
  return hit;
}
