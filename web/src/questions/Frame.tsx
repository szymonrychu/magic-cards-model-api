/** The window a question sits in. A "bar" goes where it covers no card that can
 * be picked; a "sheet" is a window of its own. Both fold to show the board. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { place, room, type Box } from "./place";

export interface FrameProps {
  mode: "sheet" | "bar";
  title: string;
  /** The source's own text. */
  text: string;
  prompt: string;
  folded: boolean;
  onFold: (folded: boolean) => void;
  /** Ids of the cards the bar must not cover. */
  keep?: string[];
  /** The bar goes beside this card when it can. */
  beside?: string | null;
  children?: ReactNode;
  footer: ReactNode;
}

const boxOf = (e: Element): Box => {
  const r = e.getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height };
};

const AVOID = ".panel, [data-testid=main-button], [data-testid=turn], [data-testid=phase], [data-testid=pass-until], [data-testid=more]";

/** Keeps the bar, or the room of a sheet, right after every render: the board
 * or the question's own words may have moved. */
function usePlace(bar: boolean, keep: string[], beside: string | null | undefined) {
  const ref = useRef<HTMLElement>(null);
  const [at, setAt] = useState<{ left: number; top: number; width?: number; height?: number } | null>(null);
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
    let next: NonNullable<typeof at>;
    if (bar) {
      const cards = outside("[data-card-id]");
      const anchor = beside ? cards.find((e) => e.getAttribute("data-card-id") === beside) : undefined;
      const kept = cards.filter((e) => keep.includes(e.getAttribute("data-card-id")!));
      const spot = place(
        { w: safe.w, h: safe.h },
        { w: element.offsetWidth, h: element.offsetHeight },
        [...kept.map(boxOf), ...boxes("[data-testid=menu]")].filter((b) => b.w > 0).map(within),
        boxes(AVOID).map(within),
        anchor && within(boxOf(anchor)),
      );
      next = { left: spot.x + safe.x, top: spot.y + safe.y };
    } else {
      const free = room({
        view,
        panels: boxes(".panel"),
        main: boxes("[data-testid=main-button]")[0],
        lands: boxes("[data-testid=my-lands]")[0],
        hand: boxes("[data-testid=my-hand]")[0],
      });
      const [left, top] = [Math.max(free.x, safe.x), Math.max(free.y, safe.y)];
      next = {
        left,
        top,
        width: Math.min(free.x + free.w, safe.x + safe.w) - left,
        height: Math.min(free.y + free.h, safe.y + safe.h) - top,
      };
    }
    setAt((now) => (JSON.stringify(now) === JSON.stringify(next) ? now : next));
  }, [bar, keep, beside]);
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
  return { ref, at };
}

export function Frame({ mode, title, text, prompt, folded, onFold, keep = [], beside, children, footer }: FrameProps) {
  const bar = mode === "bar" || folded;
  const { ref, at } = usePlace(bar, keep, beside);
  const style = bar ? (at ? { left: at.left, top: at.top } : { visibility: "hidden" as const }) : undefined;
  useEffect(() => {
    if (mode === "sheet" && !folded) ref.current?.focus({ preventScroll: true });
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
        className={`question question-${mode}`}
        style={style}
        role="dialog"
        aria-label={title}
        tabIndex={-1}
        data-testid="decision-window"
        onKeyDown={(e) => e.key === "Escape" && onFold(true)}
      >
        <header>
          <h2>{title}</h2>
          <button type="button" data-testid="decision-fold" onClick={() => onFold(true)}>
            Show board
          </button>
        </header>
        {text && (
          <p className="question-text" tabIndex={0}>
            {text}
          </p>
        )}
        <p className="question-prompt">{prompt}</p>
        {children && <div className="question-body">{children}</div>}
        <footer>{footer}</footer>
      </section>
    </div>
  );
}
