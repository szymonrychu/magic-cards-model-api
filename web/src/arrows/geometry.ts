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

/** The point at t. The height is nought at both ends, so both land exactly. */
function arc(g: Curve, t: number) {
  const s = Math.sin(Math.PI * t);
  const z = g.z * Math.sin(Math.PI * Math.pow(t, 1.25));
  const x = g.a[0] + (g.b[0] - g.a[0]) * t + g.n[0] * g.bend * s;
  const y = g.a[1] + (g.b[1] - g.a[1]) * t + g.n[1] * g.bend * s;
  const k = g.D / (g.D - z);
  return { x: g.W / 2 + (x - g.W / 2) * k, y: g.H / 2 + (y - g.H / 2) * k - z * 0.75 * k, k, z, gx: x, gy: y };
}

function headAt(g: Curve, p: number, kind: Kind, hl: number) {
  const e = arc(g, p);
  const f = arc(g, Math.max(0, p - 0.06));
  const len = Math.hypot(e.x - f.x, e.y - f.y) || 1;
  const dx = (e.x - f.x) / len;
  const dy = (e.y - f.y) / len;
  const poly = HEAD[kind].map(([b, s]): Point => [e.x - dx * b * hl - dy * s * hl, e.y - dy * b * hl + dx * s * hl]);
  return { tip: [e.x, e.y] as Point, poly, dir: [dx, dy] as Point };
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
  /** Leave from the left edge (a stack row) or the edge facing the other side. */
  side?: "left" | "face";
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
}

export interface Table {
  W: number;
  H: number;
  phone: boolean;
  /** Text the heads stay off. */
  keep: Box[];
  /** Tips already placed: x, y, radius. */
  taken: [number, number, number][];
}

/** Where the arrow leaves its source: on its edge, towards the target. */
function edgePoint(A: Box, to: Point, side: Request["side"], j: number, m: number): Point {
  const cx = A.l + A.w / 2;
  const cy = A.t + A.h / 2;
  const off = m > 1 ? (j - (m - 1) / 2) / m : 0;
  if (side === "left") return [A.l, cy + off * A.h * 0.8];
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

/** Choose where to land: inside the target, the head clear of names and numbers,
 * fanned beside its siblings. */
export function planArrow(q: Request, table: Table): Plan {
  const { W, H, keep, taken, phone } = table;
  const { from: A, to: B, kind, i, n } = q;
  const small = Math.min(B.w, B.h);
  const base = clamp(small * 0.36, phone ? 14 : 16, Math.max(phone ? 18 : 20, Math.min(W, H) * 0.032));
  const centre: Point = [B.l + B.w / 2, B.t + B.h / 2];
  const spread = n > 1 ? i - (n - 1) / 2 : 0;
  const pref: Point = q.prefer
    ? [B.l + B.w * q.prefer[0], B.t + B.h * q.prefer[1]]
    : [B.l + B.w * clamp(0.56 + spread * (n > 2 ? 0.3 : 0.34), 0.1, 0.92), B.t + B.h * 0.48];
  let best: Plan | null = null;
  for (const sc of [1, 0.82, 0.66, 0.54]) {
    const hl = base * sc * (kind === "buddy" ? 0.8 : 1);
    const a = edgePoint(A, centre, q.side, q.j, q.m);
    const dist = Math.hypot(centre[0] - a[0], centre[1] - a[1]);
    let nx = -(centre[1] - a[1]) / (dist || 1);
    let ny = (centre[0] - a[0]) / (dist || 1);
    // the bend is always measured towards the left of the screen
    if (nx > 0) [nx, ny] = [-nx, -ny];
    const steep = centre[1] - a[1] > Math.abs(centre[0] - a[0]) * 0.5;
    const z0 = clamp(dist * (steep ? 0.2 : 0.34), hl * 1.4, Math.max(hl * 1.4, Math.min(W, H) * 0.18)) * (q.lift ?? 1);
    const fan = spread * Math.max(hl * 1.7, dist * 0.09) * (nx < 0 ? -1 : 1);
    const bend0 = q.side === "left" ? Math.min(dist * 0.22, hl * 3) : n > 1 ? fan : dist * 0.07;
    for (const zk of q.lift ? [1, 0.8, 1.25] : [1, 0.55, 1.5, 0.15]) {
      for (const bk of [0, 1, -1, 2.2, -2.2]) {
        const g: Curve = { a, b: [0, 0], n: [nx, ny], bend: bend0 + bk * hl * 1.4, z: z0 * zk, D: 2.4 * Math.max(W, H), W, H };
        for (const fx of PLACES) {
          for (const fy of PLACES) {
            const tip: Point = [B.l + B.w * fx, B.t + B.h * fy];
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
            }
            if (!best || cost < best.cost) best = { cost, g: { ...g, b: [tip[0], tip[1]] }, hl, tip };
          }
        }
      }
    }
    if (best!.cost < 300) break;
  }
  return best!;
}

/** To the pointer, where there is nothing to land on. */
export function planFree(from: Box, at: Point, table: Table): Plan {
  const { W, H, phone } = table;
  const a = edgePoint(from, at, undefined, 0, 1);
  const d = Math.hypot(at[0] - a[0], at[1] - a[1]);
  const hl = phone ? 16 : clamp(Math.min(W, H) * 0.026, 20, 40);
  const g: Curve = {
    a,
    b: at,
    n: [-(at[1] - a[1]) / (d || 1), (at[0] - a[0]) / (d || 1)],
    bend: d * 0.05,
    z: clamp(d * 0.34, hl, Math.max(hl, Math.min(W, H) * 0.2)),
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
  // the ribbon stops inside the head
  let te = p;
  const cut = hl * (kind === "block" ? 0.9 : 0.72);
  while (te > 0.02) {
    const m = arc(g, te);
    if (Math.hypot(m.x - head.tip[0], m.y - head.tip[1]) >= cut) break;
    te -= 0.008;
  }
  const N = 36;
  const W0 = (quiet ? hl * 0.3 : Math.max(phone ? 9.5 : 0, hl * (kind === "block" ? 0.6 : 0.66))) * (q.thin ?? 1);
  const L: Point[] = [], R: Point[] = [], M: Point[] = [], shadow: Point[] = [];
  const info: { x: number; y: number; dx: number; dy: number; wd: number }[] = [];
  for (let i = 0; i <= N; i++) {
    const t = (te * i) / N;
    const m = arc(g, t);
    const m2 = arc(g, Math.min(1, t + 0.004));
    const m1 = arc(g, Math.max(0, t - 0.004));
    const len = Math.hypot(m2.x - m1.x, m2.y - m1.y) || 1;
    const dx = (m2.x - m1.x) / len;
    const dy = (m2.y - m1.y) / len;
    const wd = (W0 * (0.36 + (0.64 * i) / N) * m.k) / 2;
    L.push([m.x - dy * wd, m.y + dx * wd]);
    R.push([m.x + dy * wd, m.y - dx * wd]);
    M.push([m.x, m.y]);
    info.push({ x: m.x, y: m.y, dx, dy, wd });
    shadow.push([m.gx + m.z * 0.22, m.gy + m.z * 0.3]);
  }
  const body = L.concat(R.slice().reverse());
  const depth = quiet || q.broken ? 0 : clamp(W0 * 0.34, 2, 11);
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
        Math.max(1.4, W0 * 0.2),
      );
    }
  }
  if (!q.broken && kind === "block") {
    deco = line(M.slice(2), "#2b1c00", Math.max(2.4, W0 * 0.32), 'stroke-linecap="round"') + line(M.slice(2), "#fffdf0", Math.max(1, W0 * 0.14), 'stroke-linecap="round"');
  }
  if (!q.broken && kind === "attack") {
    const w = Math.max(1.6, W0 * 0.2);
    deco = line(M, "#f4e6ff", w, `stroke-dasharray="${rnd(w)} ${rnd(W0 * 0.7)}" stroke-linecap="round"`);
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
    `<g opacity="${quiet ? 0.14 : 0.22}" class="ar-shadow">` +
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
    for (let i = 0; i < N; i += 5) {
      const to = Math.min(N, i + 4);
      s += poly(L.slice(i, to).concat(R.slice(i, to).reverse()), `url(#${gid})`, `stroke="${c.dark}" stroke-width="${rnd(sw)}"`);
    }
  } else {
    s += poly(body, `url(#${gid})`) + poly(lit.concat(M.slice().reverse()), "#fff", 'opacity=".22"');
    s += line(lit, "#fff", sw, 'stroke-opacity=".75" stroke-linejoin="round"') + line(litL ? R : L, c.dark, sw, 'stroke-linejoin="round"');
  }
  s += deco + poly(f1, lit1 ? c.lite : c.mid) + poly(f2, lit1 ? c.mid : c.lite);
  s += poly(hp, "none", `stroke="${c.dark}" stroke-width="${rnd(Math.max(1, hl * 0.07))}" stroke-linejoin="round"`);
  s += line(lit1 ? hp.slice(0, 2) : [hp[hp.length - 1], hp[0]], "#fff", sw);
  // the collar where it leaves the source
  s += `<ellipse cx="${rnd(g.a[0])}" cy="${rnd(g.a[1])}" rx="${rnd(W0 * 0.34)}" ry="${rnd(W0 * 0.26)}" fill="${c.mid}" stroke="${c.lite}" stroke-width="${rnd(sw)}"/>`;
  return s + "</g>";
}
