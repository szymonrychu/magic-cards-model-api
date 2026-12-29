// The pointer on the board's cards: tap, long press, push up and drag, and the
// mouse resting on a card.
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import { hold, HOLD_MS, move, press, release, type Press } from "./gesture";

export interface Drag {
  id: string;
  x: number;
  y: number;
}

interface Options {
  onHold(id: string): void;
  onPlay(id: string): void;
}

const cardAt = (target: EventTarget) => {
  const card = (target as HTMLElement).closest<HTMLElement>("[data-card-id]");
  // questions and viewers show their own cards
  return card?.closest(".question-layer, .viewer-layer, .zoom-layer") ? null : card;
};

export function useCardGestures(options: Options) {
  const live = useRef(options);
  useEffect(() => {
    live.current = options;
  });
  /** What the next click came from; null for a key or a script. */
  const pointer = useRef<string | null>(null);
  const swallow = useRef(false);
  const ending = useRef(() => {});
  const [drag, setDrag] = useState<Drag | null>(null);
  const [hover, setHover] = useState<{ id: string; x: number } | null>(null);
  useEffect(() => () => ending.current(), []);

  function down(event: PointerEvent) {
    ending.current();
    pointer.current = event.pointerType;
    swallow.current = false;
    setHover(null);
    const element = cardAt(event.target);
    if (!element || event.button !== 0) return;
    const id = element.dataset.cardId!;
    let state: Press = press(event.clientX, event.clientY, !!element.closest('[data-testid="my-hand"]'));
    const timer = setTimeout(() => {
      state = hold(state);
      if (!state.held) return;
      swallow.current = true;
      live.current.onHold(id);
    }, HOLD_MS);
    const onMove = (e: globalThis.PointerEvent) => {
      if (e.pointerId !== event.pointerId) return;
      state = move(state, e.clientX, e.clientY);
      if (state.moved) clearTimeout(timer);
      if (state.dragging) setDrag({ id, x: e.clientX, y: e.clientY });
    };
    const onEnd = (e: globalThis.PointerEvent) => {
      if (e.pointerId !== event.pointerId) return;
      ending.current();
      const result = e.type === "pointercancel" ? "none" : release(state, e.clientY);
      if (result !== "tap") swallow.current = true;
      if (result === "play") live.current.onPlay(id);
    };
    ending.current = () => {
      clearTimeout(timer);
      removeEventListener("pointermove", onMove);
      removeEventListener("pointerup", onEnd);
      removeEventListener("pointercancel", onEnd);
      setDrag(null);
      ending.current = () => {};
    };
    addEventListener("pointermove", onMove);
    addEventListener("pointerup", onEnd);
    addEventListener("pointercancel", onEnd);
  }

  return {
    drag,
    hover,
    /** Read once by the click it belongs to. */
    takePointer() {
      const type = pointer.current;
      pointer.current = null;
      return type;
    },
    bind: {
      onPointerDown: down,
      onKeyDown: () => {
        pointer.current = null;
        swallow.current = false;
      },
      onClickCapture: (event: MouseEvent) => {
        // the click that ends a long press or a drag does nothing
        if (swallow.current) event.stopPropagation();
        swallow.current = false;
      },
      // no browser menu over a long press
      onContextMenu: (event: MouseEvent) => event.preventDefault(),
      onPointerOver: (event: PointerEvent) => {
        if (event.pointerType !== "mouse") return;
        const id = cardAt(event.target)?.dataset.cardId;
        setHover(id ? { id, x: event.clientX } : null);
      },
      onPointerLeave: () => setHover(null),
    },
  };
}
