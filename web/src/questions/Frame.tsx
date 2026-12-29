/** The window a question sits in. A "bar" goes where it covers no card that can
 * be picked; a "sheet" is a window of its own. Both fold to show the board. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { isTextField } from "../play/keys";
import type { Size } from "../viewers/fit";
import { FitBoxes } from "../viewers/useFit";
import { place, room, type Box } from "./place";
import { rail } from "./rail";

export interface FrameProps {
  mode: "sheet" | "bar";
  title: string;
  /** The text of what asks. */
  text: string;
  /** `text` is the asking ability itself, not just its card. */
  named?: boolean;
  prompt: string;
  folded: boolean;
  onFold: (folded: boolean) => void;
  /** Ids of the cards the bar must not cover. */
  keep?: string[];
  /** A sheet with no cards in it, which a narrow column can hold. */
  narrow?: boolean;
  /** A low strip with no heading: above our numbers on an upright phone, so
   * that every card stays in sight. */
  low?: boolean;
  /** The bar goes beside this card when it can. */
  beside?: string | null;
  children?: ReactNode;
  footer: ReactNode;
}

const boxOf = (e: Element): Box => {
  const r = e.getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height };
};

const NEVER = ".panel, [data-testid=turn], [data-testid=phase], [data-testid=phase-strip], [data-testid=main-button], [data-testid=opp-hand] .card-back, [data-testid=opp-hand] .known-card";
const BUTTONS = ["pass-until", "more", "undo", "keep-priority", "menu", "log-button", "decklist", "sideboard", "main-button"].map((id) => `[data-testid=${id}]`).join();

/** Keeps the bar, or the room of a sheet, right after every render: the board
 * or the question's own words may have moved. */
function usePlace(bar: boolean, narrow: boolean, low: boolean, keep: string[], beside: string | null | undefined) {
  const ref = useRef<HTMLElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; width?: number; height?: number } | null>(null);
  const [boxes, setBoxes] = useState<Size[] | null>(null);
  const measure = useCallback(() => {
    const element = ref.current;
    if (!element) return;
    const outside = (selector: string) => [...document.querySelectorAll(selector)].filter((e) => !e.closest(".question-layer, .viewer-layer"));
    const boxes = (selector: string) => outside(selector).map(boxOf).filter((b) => b.w > 0);
    const view = { w: innerWidth, h: innerHeight };
    // the insets the layer is padded by: nothing goes under a notch or the home bar
    const pad = getComputedStyle(element.parentElement!.querySelector(".safe-insets")!);
    const inset = (side: string) => parseFloat(pad.getPropertyValue(`padding-${side}`)) || 0;
    const safe = { x: inset("left"), y: inset("top"), w: view.w - inset("left") - inset("right"), h: view.h - inset("top") - inset("bottom") };
    const within = (b: Box): Box => ({ ...b, x: b.x - safe.x, y: b.y - safe.y });
    const ours = boxes(".panel-my")[0];
    if (low && ours && view.w < 500 && view.h > view.w) {
      const width = Math.round(safe.w - 8);
      element.style.width = `${width}px`;
      const above = { left: Math.round(safe.x + 4), top: Math.round(ours.y - element.offsetHeight - 4), width };
      setAt((now) => (JSON.stringify(now) === JSON.stringify(above) ? now : above));
      return;
    }
    const column = rail(view, boxes("[data-testid=my-lands]")[0], boxes(BUTTONS));
    const stacked = boxes("[data-testid=stack-panel]").length > 0;
    let next: NonNullable<typeof at> | null = null;
    // a window with no cards to show takes the empty side column when it fits
    if (column && (bar || narrow)) {
      element.style.width = `${column.w}px`;
      const fits = element.scrollHeight <= column.h;
      if (!fits) element.style.width = "";
      // the stack list moves below it
      else if (bar) next = { left: column.x, top: stacked ? column.y : Math.round(column.y + (column.h - element.offsetHeight) / 2), width: column.w };
      else next = { left: column.x, top: column.y, width: column.w, height: stacked ? element.offsetHeight : column.h };
    } else element.style.width = "";
    if (!next && bar) {
      const cards = outside("[data-card-id]");
      const anchor = beside ? cards.find((e) => e.getAttribute("data-card-id") === beside) : undefined;
      const kept = cards.filter((e) => keep.includes(e.getAttribute("data-card-id")!));
      const spot = place(
        { w: safe.w, h: safe.h },
        { w: element.offsetWidth, h: element.offsetHeight },
        [...kept.map(boxOf), ...boxes("[data-testid=menu-popup]")].filter((b) => b.w > 0).map(within),
        boxes(`${BUTTONS}, [data-testid=stack-panel]`).map(within),
        anchor && within(boxOf(anchor)),
        // only a phone upright has no other place than our hand
        boxes(view.w < 500 ? NEVER : `${NEVER}, [data-testid=my-hand] .card`).map(within),
      );
      next = { left: spot.x + safe.x, top: spot.y + safe.y };
    } else if (!next) {
      const bands = boxes("[data-testid=turn], [data-testid=phase], [data-testid=phase-strip]");
      const strip = bands.length
        ? {
            x: Math.min(...bands.map((b) => b.x)),
            y: Math.min(...bands.map((b) => b.y)),
            w: Math.max(...bands.map((b) => b.x + b.w)) - Math.min(...bands.map((b) => b.x)),
            h: Math.max(...bands.map((b) => b.y + b.h)) - Math.min(...bands.map((b) => b.y)),
          }
        : undefined;
      const seen = {
        view,
        panels: boxes(".panel"),
        main: boxes("[data-testid=main-button]")[0],
        lands: boxes("[data-testid=my-lands]")[0],
        hand: boxes("[data-testid=my-hand]")[0],
        strip,
        stack: boxes("[data-testid=stack-panel]")[0],
      };
      // their card backs stay in sight as well
      const backs = boxes("[data-testid=opp-hand]")[0];
      const clip = (free: Box) => {
        const [left, top] = [Math.max(free.x, safe.x), Math.max(free.y, safe.y, backs ? backs.y + backs.h + 2 : 0)];
        return {
          left,
          top,
          width: Math.min(free.x + free.w, safe.x + safe.w) - left,
          height: Math.min(free.y + free.h, safe.y + safe.h) - top,
        };
      };
      const beside = clip(room(seen));
      // a lying phone has no more to give
      const grown = view.h < 500 && view.w > view.h ? beside : clip(room({ ...seen, grow: true }));
      next = beside;
      const body = element.querySelector<HTMLElement>(":scope > .question-body");
      if (body) {
        const style = getComputedStyle(element);
        const px = (value: string) => parseFloat(value) || 0;
        const others = [...element.children].filter((c) => c !== body) as HTMLElement[];
        // everything of the window that is not the cards
        // a rule text that is cut short scrolls by itself
        const tall = (c: HTMLElement) => Math.min(c.scrollHeight, px(getComputedStyle(c).maxHeight) || c.scrollHeight);
        const chrome = others.reduce((sum, c) => sum + Math.max(c.offsetHeight, tall(c)), 0) + px(style.rowGap) * others.length;
        const [padX, padY] = [px(style.paddingLeft) * 2 + 2, px(style.paddingTop) * 2 + 2];
        const sizes = [beside, grown].map((a) => ({ w: Math.floor(a.width * 0.96 - padX), h: Math.floor(a.height - chrome - padY) }));
        setBoxes((now) => (JSON.stringify(now) === JSON.stringify(sizes) ? now : sizes));
        if (element.offsetHeight + body.scrollHeight - body.clientHeight > beside.height) next = grown;
      }
    }
    setAt((now) => (JSON.stringify(now) === JSON.stringify(next) ? now : next));
  }, [bar, narrow, low, keep, beside]);
  useLayoutEffect(measure);
  useEffect(() => {
    addEventListener("resize", measure);
    addEventListener("scroll", measure, true);
    // the board lays itself out after the question has opened
    const later = setTimeout(measure, 120);
    return () => {
      clearTimeout(later);
      removeEventListener("resize", measure);
      removeEventListener("scroll", measure, true);
    };
  }, [measure]);
  return { ref, at, boxes };
}

export function Frame({ mode, title, text, named, narrow, low, prompt, folded, onFold, keep = [], beside, children, footer }: FrameProps) {
  const bar = mode === "bar" || folded;
  const { ref, at, boxes } = usePlace(bar, !!narrow, !!low, keep, beside);
  const showBoard = (
    <button type="button" data-testid="decision-fold" onClick={() => onFold(true)}>
      Show board
    </button>
  );
  // a bar placed in the side column keeps its width
  const style = bar ? (at ? { left: at.left, top: at.top, width: at.width } : { visibility: "hidden" as const }) : undefined;
  useEffect(() => {
    // whoever is typing keeps the keyboard, or their letters become commands
    if (mode === "sheet" && !folded && !isTextField(document.activeElement)) ref.current?.focus({ preventScroll: true });
  }, [mode, folded, ref]);
  if (folded) {
    return (
      <div className="question-layer">
        <div className="safe-insets" aria-hidden="true" />
        <section ref={ref} className="question question-folded" style={style} aria-label={title} data-testid="decision-window">
          <button type="button" data-testid="decision-unfold" onClick={() => onFold(false)}>
            Answer: {title}
          </button>
        </section>
      </div>
    );
  }
  return (
    <div className={`question-layer${mode === "sheet" ? " is-sheet" : ""}`} style={mode === "sheet" ? (at ?? undefined) : undefined}>
      <div className="safe-insets" aria-hidden="true" />
      <section
        ref={ref}
        className={`question question-${mode}${low ? " is-low" : ""}`}
        style={style}
        role="dialog"
        aria-label={title}
        tabIndex={-1}
        data-testid="decision-window"
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.stopPropagation();
          onFold(true);
        }}
      >
        {!low && (
          <header>
            <h2>{title}</h2>
            {showBoard}
          </header>
        )}
        {!low && text && (
          <p className={`question-text${named ? " is-named" : ""}`} tabIndex={0}>
            {text}
          </p>
        )}
        {!low && prompt && <p className="question-prompt">{prompt}</p>}
        {children && (
          <div className="question-body">
            <FitBoxes value={boxes}>{children}</FitBoxes>
          </div>
        )}
        <footer>
          {low && showBoard}
          {footer}
        </footer>
      </section>
    </div>
  );
}
