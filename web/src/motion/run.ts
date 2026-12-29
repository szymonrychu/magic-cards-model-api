/** Draws the moves: a copy flies in a layer of its own while the real card is
 * only made see-through, so it takes taps from the first moment. */
import type { Move, Pile, Spot } from "./plan";
import { landing } from "./rect";
import { duration, type MotionSetting } from "./setting";

const MOST_COPIES = 80;

export function createRunner(layer: HTMLElement, root: HTMLElement, you: () => string) {
  const running = new Set<() => void>();

  function track(animation: Animation, clean: () => void) {
    const end = () => {
      if (!running.delete(end)) return;
      animation.cancel();
      clean();
    };
    running.add(end);
    animation.onfinish = end;
  }

  function pileSpot({ pile, player }: Pile, size: { w: number; h: number }): Spot | null {
    const side = player === you() ? "my" : "opp";
    const found = root.querySelector(`[data-testid="${side}-${pile}"]`);
    if (!found) return null;
    const r = found.getBoundingClientRect();
    const scale = Math.min(1, r.height / size.h, r.width / size.w);
    return { x: r.x + r.width / 2, y: r.y + r.height / 2, w: size.w * scale, h: size.h * scale, turned: false, zone: pile };
  }

  function copy(source: Element, at: Spot): HTMLElement {
    const ghost = source.cloneNode(true) as HTMLElement;
    for (const element of [ghost, ...ghost.querySelectorAll("*")]) {
      for (const name of ["data-card-id", "data-testid", "data-stack-row", "aria-label", "id"]) element.removeAttribute(name);
    }
    ghost.classList.remove("is-tapped");
    ghost.setAttribute("aria-hidden", "true");
    ghost.setAttribute("tabindex", "-1");
    Object.assign(ghost.style, { position: "fixed", left: `${at.x - at.w / 2}px`, top: `${at.y - at.h / 2}px`, width: `${at.w}px`, height: `${at.h}px`, margin: "0", zIndex: "1", transition: "none" });
    layer.appendChild(ghost);
    return ghost;
  }

  const pose = (from: Spot, to: Spot) => `translate(${from.x - to.x}px, ${from.y - to.y}px) rotate(${from.turned ? 90 : 0}deg) scale(${from.w / to.w})`;

  function fly(source: Element, from: Spot, to: Spot, ms: number, flip: "in" | "out" | null, hide: Element | null) {
    const ghost = copy(source, to);
    const turned = to.turned ? 90 : 0;
    const middle = `translate(${(from.x - to.x) / 2}px, ${(from.y - to.y) / 2 - to.h * 0.12}px) rotate(${(turned + (from.turned ? 90 : 0)) / 2}deg) scale(${((from.w / to.w + 1) / 2) * 1.12})`;
    if (flip) {
      const back = document.createElement("span");
      back.className = "card-back";
      Object.assign(back.style, { left: "0", top: "0", width: "100%", height: "100%", zIndex: "2" });
      ghost.appendChild(back);
      const shows = flip === "in" ? [1, 1, 0, 0] : [0, 0, 1, 1];
      back.animate(shows.map((opacity, i) => ({ opacity, offset: [0, 0.49, 0.5, 1][i] })), { duration: ms, fill: "forwards" });
      ghost.animate(
        [{ scale: "1 1" }, { scale: "0.06 1", offset: 0.5 }, { scale: "1 1" }],
        { duration: ms, easing: "ease-in-out" },
      );
    }
    const animation = ghost.animate([{ transform: pose(from, to) }, { transform: middle }, { transform: `rotate(${turned}deg)` }], { duration: ms, easing: "ease-in-out", fill: "both" });
    const unhide = hide?.animate([{ opacity: 0 }, { opacity: 0 }], { duration: ms });
    track(animation, () => {
      ghost.remove();
      unhide?.cancel();
    });
  }

  return {
    finish() {
      for (const end of [...running]) end();
    },
    run(moves: Move[], before: Map<string, Element>, after: Map<string, Element>, setting: MotionSetting) {
      let copies = 0;
      for (const move of moves) {
        const ms = duration(setting, move.theirs);
        if (!ms) return;
        const element = after.get(move.id);
        const old = before.get(move.id);
        if (move.kind === "shift") {
          if (!element) continue;
          const { from, to } = move;
          const turn = (from.turned ? 90 : 0) - (to.turned ? 90 : 0);
          const animation = element.animate(
            [{ translate: `${from.x - to.x}px ${from.y - to.y}px`, rotate: `${turn}deg`, scale: `${from.w / to.w}` }, { translate: "0px 0px", rotate: "0deg", scale: "1" }],
            { duration: ms, easing: "ease-out" },
          );
          landing.set(element, new DOMRect(to.x - (to.turned ? to.h : to.w) / 2, to.y - (to.turned ? to.w : to.h) / 2, to.turned ? to.h : to.w, to.turned ? to.w : to.h));
          track(animation, () => landing.delete(element));
        } else if (move.kind === "appear") {
          if (element) track(element.animate([{ scale: "0.3", opacity: 0 }, { scale: "1", opacity: 1 }], { duration: ms, easing: "ease-out" }), () => {});
        } else if (copies < MOST_COPIES) {
          copies++;
          if (move.kind === "fade") {
            const last = old && lastSeen.get(old);
            if (!old || !last) continue;
            const ghost = copy(old, last);
            const animation = ghost.animate([{ opacity: 1, transform: `rotate(${last.turned ? 90 : 0}deg)` }, { opacity: 0, transform: `rotate(${last.turned ? 90 : 0}deg) scale(0.6)` }], { duration: ms, fill: "both" });
            track(animation, () => ghost.remove());
            continue;
          }
          // onto the stack the card itself flies, not the row's little picture
          const source = move.kind === "fly" && !("pile" in move.to) && move.to.zone === "stack" ? (old ?? element) : (element ?? old);
          if (!source || move.kind !== "fly") continue;
          const shown = ("pile" in move.from ? move.to : move.from) as Spot;
          const from = "pile" in move.from ? pileSpot(move.from, shown) : move.from;
          const to = "pile" in move.to ? pileSpot(move.to, shown) : move.to;
          if (!from || !to) continue;
          const secret = (end: Spot | Pile) => "pile" in end && (end.pile === "library" || (end.pile === "hand" && end.player !== you()));
          fly(source, from, to, ms, secret(move.from) ? "in" : secret(move.to) ? "out" : null, element ?? null);
        }
      }
    },
  };
}

/** Where a card was when last looked at, for one that is gone. */
export const lastSeen = new WeakMap<Element, Spot>();
