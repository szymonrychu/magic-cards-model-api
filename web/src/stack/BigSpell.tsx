// The opponent's spell, large beside the stack for a moment. It covers no life,
// count, hand, button or target, and stays after a tap.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Board } from "../api/types";
import { picture, textOf } from "./words";

export const SHOWN_MS = 1500;
const ASPECT = 88 / 63;
const HARD =
  ".dock > *, [data-testid$=-life], [data-testid$=-library], [data-testid$=-graveyard], [data-testid$=-exile], [data-testid$=-hand-count], [data-testid$=-hand] .card, [data-testid$=-hand] .card-back, [data-testid=phase], [data-testid=turn], .phase-strip, button.button, .pass-status";

/** The largest place beside the stack that covers nothing that matters. */
function place(root: HTMLElement, stack: DOMRect, targets: string[]) {
  const rects = (selector: string) => [...root.querySelectorAll(selector)].map((e) => e.getBoundingClientRect());
  const hard = [...rects(HARD), ...targets.flatMap((id) => rects(`.zone [data-card-id="${CSS.escape(id)}"]`))].filter((r) => r.width);
  const cards = rects("[data-testid$=-lands] .card, [data-testid$=-creatures] .card");
  // the screen without its unsafe edges
  const probe = root.querySelector(":scope > .safe-probe");
  const edge = probe ? getComputedStyle(probe) : null;
  const inset = (side: "paddingTop" | "paddingRight" | "paddingBottom" | "paddingLeft") => (edge ? parseFloat(edge[side]) || 0 : 0);
  // on a phone the card starts below the opponent's counts, which stay in sight
  const phone = Math.min(innerWidth, innerHeight) < 500 && innerHeight > innerWidth;
  const counts = phone ? rects("[data-testid^=opp-][data-zone]") : [];
  const [minX, minY] = [inset("paddingLeft") + 4, Math.max(inset("paddingTop"), ...counts.map((r) => r.bottom)) + 4];
  const [W, H] = [innerWidth - inset("paddingRight") - 4, innerHeight - inset("paddingBottom") - 4];
  const most = Math.min(Math.max(stack.width * 1.4, 160), innerWidth * 0.5, 420, (innerHeight * 0.55) / ASPECT);
  const over = (l: number, t: number, w: number, r: DOMRect) => l < r.right && l + w > r.left && t < r.bottom && t + w * ASPECT > r.top;
  // left of the stack, or right of it when the stack lies on the left
  const sides = (w: number) => [stack.left - 6 - w, stack.right + 6].filter((x) => x >= minX && x + w <= W);
  let best = null as { score: number; w: number; x: number; y: number } | null;
  for (let w = Math.floor(most); w >= Math.min(most, 72); w -= 6) {
    for (const x of sides(w)) {
      for (let y = minY; y + w * ASPECT <= H; y += 6) {
        if (hard.some((r) => over(x, y, w, r))) continue;
        const covered = cards.filter((r) => over(x, y, w, r)).length;
        const score = w - covered * w * 0.03 - Math.abs(y + (w * ASPECT) / 2 - (stack.top + stack.height / 2)) * 0.02;
        if (!best || score > best.score) best = { score, w, x, y };
      }
    }
    if (best && best.w - w > 60) break;
  }
  const w = Math.min(most, 140);
  return best ?? { w, x: Math.max(minX, stack.left - 6 - w), y: Math.max(minY, stack.top) };
}

/** A picture of this card that the page already holds. */
function held(name: string): { src: string; whole: boolean } | null {
  let found: { src: string; whole: boolean } | null = null;
  for (const image of document.images) {
    if (!image.complete || !image.naturalWidth) continue;
    const url = new URL(image.src, location.href);
    if (!url.pathname.endsWith("/card-art") || url.searchParams.get("name") !== name) continue;
    const whole = url.searchParams.get("size") !== "art_crop";
    if (!found || whole) found = { src: image.src, whole };
  }
  return found;
}

export function BigSpell({ board }: { board: Board }) {
  const [seen, setSeen] = useState(() => new Set(board.stack.map((o) => o.id)));
  const [shown, setShown] = useState<{ id: string; kept: boolean } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<string | null>(null);
  const ref = useRef<HTMLButtonElement>(null);
  const fresh = board.stack.filter((o) => !seen.has(o.id));
  if (fresh.length) {
    setSeen(new Set([...seen, ...fresh.map((o) => o.id)]));
    const theirs = fresh.find((o) => o.controller !== board.you);
    if (theirs) setShown({ id: theirs.id!, kept: false });
  }
  const object = shown && board.stack.find((o) => o.id === shown.id);

  useEffect(() => {
    if (!shown || shown.kept) return;
    const timer = setTimeout(() => setShown(null), SHOWN_MS);
    return () => clearTimeout(timer);
  }, [shown]);

  useLayoutEffect(() => {
    const element = ref.current;
    const root = element?.closest<HTMLElement>(".game-page");
    const stack = root?.querySelector("[data-testid=stack-panel]");
    if (!element || !root || !stack || !object) return;
    // nor any card an arrow of the stack ends on
    const at = place(root, stack.getBoundingClientRect(), board.stack.flatMap((o) => (o.target_refs ?? []).map((t) => t.id)));
    Object.assign(element.style, { left: `${at.x}px`, top: `${at.y}px`, width: `${at.w}px`, height: `${Math.round(at.w * ASPECT)}px`, visibility: "visible" });
  });

  if (!object) return null;
  const large = picture(object, board, "large");
  const ready = large !== null && loaded === large;
  const source = "source" in object ? object.source : null;
  const small = ready ? null : held(source?.name ?? object.name ?? "");
  const cost = "mana_cost" in object ? object.mana_cost : null;
  const type = object.kind === "ability" ? `Ability of ${source?.name ?? object.name}` : "type_line" in object ? object.type_line : null;
  return (
    <button
      type="button"
      ref={ref}
      className={`big-spell${shown!.kept ? " is-kept" : ""}`}
      data-testid="big-spell"
      data-big-spell={object.id}
      aria-label={`${object.name}, ${object.controller}. ${textOf(object)}`}
      onClick={() => setShown(shown!.kept ? null : { id: object.id!, kept: true })}
    >
      {/* what is at hand until the large picture is there: a smaller one, and the words */}
      {!ready && (
        <span className="big-words">
          {small && <img className={small.whole ? "big-held-whole" : "big-held-art"} src={small.src} alt="" draggable={false} />}
          {!small?.whole && (
            <>
              <b>
                {object.name} {cost}
              </b>
              <span>{type}</span>
              <span>{textOf(object)}</span>
            </>
          )}
        </span>
      )}
      {large && failed !== large && (
        <img className={`big-picture${ready ? " is-ready" : ""}`} src={large} alt="" draggable={false} onLoad={() => setLoaded(large)} onError={() => setFailed(large)} />
      )}
      {ready && object.kind === "ability" && <span className="big-ability">{textOf(object)}</span>}
    </button>
  );
}
