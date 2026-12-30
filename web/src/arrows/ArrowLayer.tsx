/** All arrows in one SVG layer that takes no input. It reads where things are
 * from the page, so arrows follow cards through every change of layout.
 *
 * Hook for the buddy (F8): any element with `data-buddy-arrow="<card id>"` gets
 * a quiet arrow from itself to that card. */
import { useEffect, useLayoutEffect, useRef } from "react";
import type { Board } from "../api/types";
import { motionSetting } from "../motion/setting";
import { HOLD_MS, SLOP } from "../play/gesture";
import { endElement, visibleBox } from "./dom";
import { aimedAt, box, drawArrow, planArrow, planFree, SNAP, type Box, type Drawing, type Plan, type Request, type Table } from "./geometry";
import { drawPlates, plateSources } from "./plates";
import { endOf, keyOf, type Aim, type End, type Spec } from "./specs";
import "./arrows.css";

const KEEP = '.zone .card-name, .zone .card-stats b, .zone .chip, .card-count, .life, .mark, [class~="mana"], .panel-name';
const NEVER = ".panel .life, .panel .pile > span, .pass-status";
const GROW_MS = 420;

interface Arrow extends Drawing {
  plan: Plan;
  big: boolean;
}

interface Found {
  spec: Spec;
  from: HTMLElement;
  to: HTMLElement;
  A: Box;
  B: Box;
}

function createPainter(root: HTMLElement, under: SVGSVGElement, over: SVGSVGElement, plates: HTMLDivElement, input: () => { specs: Spec[]; aim: Aim | null; board: Board }) {
  let signature = "";
  let arrows: Arrow[] = [];
  let aimed: Arrow | null = null;
  let pointer: [number, number] | null = null;
  let hover: string | null = null;
  let focus: string | null = null;
  /** Lit by a finger's tap, which has no hover. */
  let tapped: string | null = null;
  /** The last press: by what, where and when. */
  let down: { type: string; at: [number, number]; time: number } | null = null;
  let snapped: Element | null = null;
  let frame = 0;
  let growing = 0;
  let drawn = new Set<string>();

  const boxes = (selector: string) =>
    [...root.querySelectorAll(selector)].map((e) => {
      const r = e.getBoundingClientRect();
      return box(r.left - 1, r.top - 1, r.width + 2, r.height + 2);
    });
  const table = (): Table => ({
    W: innerWidth,
    H: innerHeight,
    phone: Math.min(innerWidth, innerHeight) < 500,
    keep: boxes(KEEP),
    never: boxes(NEVER),
    taken: [],
  });

  function request(found: Found, all: Found[]): Request {
    const { spec } = found;
    const to = keyOf(spec.to);
    const from = keyOf(spec.from);
    const siblings = all.filter((f) => keyOf(f.spec.to) === to).sort((a, b) => a.A.l - b.A.l);
    const out = all.filter((f) => keyOf(f.spec.from) === from).sort((a, b) => a.B.t - b.B.t);
    const row = found.from.matches("[data-stack-row], [data-stack-folded], [data-stack-head]");
    return {
      kind: spec.kind,
      from: found.A,
      to: found.B,
      // a row is left towards the middle of the screen
      side: row ? (found.A.l + found.A.w / 2 > innerWidth / 2 ? "left" : "right") : spec.kind === "block" || spec.kind === "attack" ? "face" : undefined,
      i: siblings.indexOf(found),
      n: siblings.length,
      j: out.indexOf(found),
      m: out.length,
      edge: "player" in spec.to || "pile" in spec.to,
      // a stack row is landed on near its left
      prefer: found.to.matches("[data-stack-row]") ? [0.1, 0.5] : undefined,
    };
  }

  /** The part of a card no later card of its row lies on: the buddy's arrow is
   * short, so it has to end where the card it means can be seen. */
  function uncovered(card: HTMLElement): Box {
    const b = visibleBox(card, root);
    for (let next = card.nextElementSibling; next; next = next.nextElementSibling) {
      const left = next.matches(".card") ? next.getBoundingClientRect().left : 0;
      if (left > b.l && left < b.r) return box(b.l, b.t, left - b.l, b.h);
    }
    return b;
  }

  function find(): Found[] {
    const { specs, board } = input();
    const you = board.you ?? "";
    const quiet = [...root.querySelectorAll<HTMLElement>("[data-buddy-arrow]")].map((element) => ({
      element,
      spec: { from: { card: "buddy" } as End, to: endOf(board, element.dataset.buddyArrow!), kind: "buddy" as const },
    }));
    return [...specs.map((spec) => ({ spec, element: null as HTMLElement | null })), ...quiet].flatMap(({ spec, element }) => {
      const from = element ?? endElement(root, spec.from, you, true);
      const to = endElement(root, spec.to, you, false);
      return from && to && from !== to ? [{ spec, from, to, A: visibleBox(from, root), B: spec.kind === "buddy" ? uncovered(to) : visibleBox(to, root) }] : [];
    });
  }

  function layout() {
    const found = find();
    const sources = plateSources(root);
    const next = JSON.stringify([
      innerWidth,
      innerHeight,
      found.map((f) => [f.spec, f.from.matches("[data-big-spell]"), f.A, f.B]),
      found.length ? sources.map((s) => [s.textContent, s.getBoundingClientRect()]) : 0,
    ]);
    if (next === signature) return;
    signature = next;
    const ctx = table();
    const crowded = ctx.phone && ctx.W > ctx.H && found.length > 5;
    const reach = (f: Found) => Math.hypot(f.A.l + f.A.w / 2 - f.B.l - f.B.w / 2, f.A.t - f.B.t);
    const ranked = crowded ? [...found].sort((a, b) => reach(a) - reach(b)) : [];
    arrows = found.map((f, index) => {
      const q = request(f, found);
      // crowding on a lying phone: thinner, each at its own height
      if (crowded) Object.assign(q, { thin: 0.67, lift: 0.15 + (2.1 * ranked.indexOf(f)) / (found.length - 1) });
      const plan = planArrow(q, ctx);
      ctx.taken.push([plan.tip[0], plan.tip[1], plan.hl]);
      return { id: `${index}`, kind: f.spec.kind, broken: f.spec.broken, from: keyOf(f.spec.from), to: keyOf(f.spec.to), thin: q.thin, plan, big: f.from.matches("[data-big-spell]") };
    });
    // arrows that went with the board take the tap's light with them
    if (tapped && !hasArrows(tapped)) tapped = null;
    const names = new Set(arrows.map((a) => `${a.from}>${a.to}`));
    const fresh = new Set([...names].filter((n) => !drawn.has(n)));
    drawn = names;
    cancelAnimationFrame(growing);
    if (fresh.size && motionSetting() !== "off") {
      const start = performance.now();
      const step = (now: number) => {
        const x = Math.min(1, (now - start) / GROW_MS);
        paint((arrow) => (fresh.has(`${arrow.from}>${arrow.to}`) ? 0.12 + 0.88 * (1 - (1 - x) ** 3) : 1));
        if (x < 1) growing = requestAnimationFrame(step);
      };
      step(start);
    } else paint(() => 1);
    const bounds = [...under.querySelectorAll("g.ar"), ...over.querySelectorAll("g.ar")].map((g) => g.getBoundingClientRect());
    drawPlates(plates, sources, (r) => bounds.some((q) => r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top));
  }

  function paint(grown: (arrow: Arrow) => number) {
    const phone = Math.min(innerWidth, innerHeight) < 500;
    const all = aimed ? [...arrows, aimed] : arrows;
    for (const [svg, big] of [[under, false], [over, true]] as const) {
      svg.innerHTML = all
        .filter((a) => a.big === big)
        .sort((a, b) => Number(b.kind === "buddy") - Number(a.kind === "buddy") || a.plan.g.z - b.plan.g.z)
        .map((a) => drawArrow(a, a.plan, grown(a), phone))
        .join("");
    }
    light();
  }

  const hasArrows = (key: string) => arrows.some((a) => a.from === key || a.to === key);
  /** While a target is chosen, or attackers or blockers are being declared:
   * who fights whom has to be read. */
  const choosing = () => !!following() || !!input().board.pending_decision?.kind.startsWith("declare_");

  const TARGETS = ".zone [data-card-id], [data-stack-row], [data-player]";

  /** The aim while its arrow follows the pointer: afterwards every press is
   * the page's own again. */
  const following = () => {
    const { aim } = input();
    return aim?.follow && aim.legal.length ? aim : null;
  };

  /** The legal target a pointer at `at` lights, and whether it lies in a gap,
   * where a tap would reach nothing by itself. */
  function pick(at: [number, number]) {
    const legal = (following()?.legal ?? []).flatMap((id) => {
      const element = root.querySelector<HTMLElement>(`.zone [data-card-id="${CSS.escape(id)}"], [data-stack-row="${CSS.escape(id)}"], [data-player="${CSS.escape(id)}"]`);
      return element ? [{ id, element, box: visibleBox(element, root) }] : [];
    });
    const top = document.elementFromPoint(...at);
    const taker = top?.closest<HTMLElement>(`${TARGETS}, [data-card-id], button, input, select, a, .question, .backdrop, .big-preview, .dock, .card-menu, .sheet, .viewer-layer, .zoom-layer, [data-stack-head]`) ?? null;
    const under = !taker ? null : taker.matches(TARGETS) ? (taker.dataset.cardId ?? taker.dataset.stackRow ?? taker.dataset.player ?? "") : "";
    return { hit: aimedAt(legal, under, at, SNAP), gap: !taker };
  }

  /** The arrow from the source to the pointer, snapping to what may be chosen. */
  function aim() {
    const { aim, board } = input();
    const was = aimed;
    snapped?.classList.remove("is-snapped");
    snapped = null;
    aimed = null;
    const aiming = !!following();
    // a finger that aims must not scroll the page under it
    if (root.classList.contains("is-aiming") !== aiming) root.classList.toggle("is-aiming", aiming);
    const source = aim && endElement(root, aim.from, board.you ?? "", true);
    if (aim && pointer && aiming && source) {
      const A = visibleBox(source, root);
      const ctx = table();
      const [x, y] = pointer;
      const found = pick(pointer).hit;
      const hit = found && { ...found, player: found.element.matches("[data-player]") };
      // nothing to draw while the pointer still rests on the source
      if (hit || x < A.l || x > A.r || y < A.t || y > A.b) {
        const to = hit && visibleBox(hit.element, root);
        const plan = hit ? planArrow({ kind: "mine", from: A, to: to!, i: 0, n: 1, j: 0, m: 1, edge: hit.player }, ctx) : planFree(A, pointer, ctx);
        aimed = { id: "aim", kind: "mine", from: keyOf(aim.from), to: hit?.id ?? "", plan, big: false };
        snapped = hit?.element ?? null;
        snapped?.classList.add("is-snapped");
      }
    }
    if (was || aimed) paint(() => 1);
  }

  function light() {
    const key = choosing() ? null : (hover ?? focus ?? tapped);
    const all = [...under.querySelectorAll<SVGGElement>("g.ar"), ...over.querySelectorAll<SVGGElement>("g.ar")];
    const any = !!key && all.some((g) => g.dataset.from === key || g.dataset.to === key);
    for (const g of all) {
      const on = any && (g.dataset.from === key || g.dataset.to === key);
      g.classList.toggle("hi", on);
      g.classList.toggle("dim", any && !on);
    }
  }

  const schedule = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      layout();
      aim();
      // a choice that begins moves no arrow, and nothing may stay dimmed under it
      if (choosing()) tapped = null;
      light();
    });
  };

  const keyAt = (target: EventTarget | null) => {
    const element = (target as Element | null)?.closest?.("[data-card-id], [data-player]") as HTMLElement | null;
    return element ? (element.dataset.cardId ?? element.dataset.player ?? null) : null;
  };
  /** A press on a gap: its tap chooses the lit target, or none. */
  let pressed: { at: [number, number]; lit: HTMLElement | null } | null = null;

  const listeners: [string, (event: PointerEvent) => void][] = [
    [
      "pointermove",
      (e) => {
        pointer = [e.clientX, e.clientY];
        if (input().aim) schedule();
      },
    ],
    [
      "pointerdown",
      (e) => {
        pointer = [e.clientX, e.clientY];
        down = { type: e.pointerType, at: pointer, time: e.timeStamp };
        const found = following() ? pick(pointer) : null;
        pressed = found?.gap ? { at: pointer, lit: found.hit?.element ?? null } : null;
        if (input().aim) schedule();
      },
    ],
    [
      "pointerup",
      (e) => {
        if (pressed && Math.hypot(e.clientX - pressed.at[0], e.clientY - pressed.at[1]) > SLOP) pressed = null;
        // a lifted finger points at nothing
        if (e.pointerType === "mouse") return;
        pointer = null;
        if (input().aim) schedule();
      },
    ],
    [
      "pointerover",
      (e) => {
        // a finger hovers over nothing
        if (e.pointerType === "touch") return;
        hover = keyAt(e.target);
        light();
      },
    ],
    ["pointercancel", () => (pressed = null)],
    [
      "click",
      (e) => {
        // A phone hands a tap on a gap to whatever button is near: the lit target
        // wins, and with none lit no target is chosen.
        const press = e.detail && following() ? pressed : null;
        pressed = null;
        if (press?.lit) {
          e.stopPropagation();
          return press.lit.click();
        }
        // a finger's tap, not a long press, a drag or a script's click
        const tap = e.detail && down && down.type !== "mouse" && e.timeStamp - down.time < HOLD_MS && Math.hypot(e.clientX - down.at[0], e.clientY - down.at[1]) <= SLOP;
        if (e.detail) {
          const element = (e.target as Element).closest<HTMLElement>("[data-card-id], [data-player], [data-big-spell]");
          const tappedKey = element ? (element.dataset.cardId ?? element.dataset.player ?? element.dataset.bigSpell ?? null) : null;
          tapped = tap && !choosing() && tappedKey !== tapped && tappedKey && hasArrows(tappedKey) ? tappedKey : null;
        }
        const handed = (e.target as Element).closest<HTMLElement>(TARGETS);
        const id = handed?.dataset.cardId ?? handed?.dataset.stackRow ?? handed?.dataset.player;
        if (press && id && following()!.legal.includes(id)) return e.stopPropagation();
        const key = keyAt(e.target);
        // only the keyboard leaves a card lit, never a click or a tap
        const kept = (e.target as Element).closest("[data-card-id], [data-player]")?.matches(":focus-visible");
        focus = kept && key !== focus ? key : null;
        hover = null;
        light();
      },
    ],
  ];

  return {
    schedule,
    start() {
      for (const [name, listener] of listeners) addEventListener(name, listener as EventListener, true);
      addEventListener("resize", schedule);
      addEventListener("scroll", schedule, true);
    },
    stop() {
      for (const [name, listener] of listeners) removeEventListener(name, listener as EventListener, true);
      removeEventListener("resize", schedule);
      removeEventListener("scroll", schedule, true);
      cancelAnimationFrame(frame);
      cancelAnimationFrame(growing);
      snapped?.classList.remove("is-snapped");
      root.classList.remove("is-aiming");
    },
  };
}

export function ArrowLayer({ board, specs, aim }: { board: Board; specs: Spec[]; aim: Aim | null }) {
  const under = useRef<SVGSVGElement>(null);
  const over = useRef<SVGSVGElement>(null);
  const plates = useRef<HTMLDivElement>(null);
  const input = useRef({ board, specs, aim });
  const painter = useRef<ReturnType<typeof createPainter> | null>(null);

  useLayoutEffect(() => {
    input.current = { board, specs, aim };
    painter.current?.schedule();
  });

  useEffect(() => {
    const root = under.current!.closest<HTMLElement>(".game-page")!;
    const own = createPainter(root, under.current!, over.current!, plates.current!, () => input.current);
    painter.current = own;
    own.start();
    // the board lays itself out, and the big spell comes and goes, on their own
    const observer = new MutationObserver((records) => {
      if (records.some((r) => !(r.target as Element).closest?.(".arrow-layer, .pass-status") && r.attributeName !== "data-snapped")) own.schedule();
    });
    observer.observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["style", "data-form", "data-buddy-arrow"] });
    own.schedule();
    return () => {
      observer.disconnect();
      own.stop();
    };
  }, []);

  return (
    <>
      <div className="arrow-layer" data-testid="arrows" aria-hidden="true">
        <svg ref={under} />
        <div ref={plates} />
      </div>
      <div className="arrow-layer from-big" aria-hidden="true">
        <svg ref={over} />
      </div>
    </>
  );
}
