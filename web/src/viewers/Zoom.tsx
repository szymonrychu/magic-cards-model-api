/** The whole card from a tile of a question or a viewer: a long press keeps it
 * up, a resting mouse shows it while it rests. It lies above every window. */
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Card } from "../api/types";
import type { CardView } from "../cards/types";
import { CardPreview } from "../play/CardPreview";
import { hold, HOLD_MS, move, press, type Press } from "../play/gesture";
import "../play/play.css";

/** A card held open: the next tap, wherever it lands, closes it and does no more. */
export function HeldPreview({ onClose, children }: { onClose: () => void; children: ReactNode }) {
  // the release of the long press that opened it may click here, and closes nothing
  const armed = useRef(false);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  // Esc closes the card and nothing under it
  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopImmediatePropagation();
      event.preventDefault();
      close.current();
    };
    addEventListener("keydown", down, true);
    return () => removeEventListener("keydown", down, true);
  }, []);
  return (
    <div onPointerDown={() => (armed.current = true)} onClick={(e) => (armed.current || !e.detail) && onClose()}>
      <div className="backdrop" />
      <div className="big-preview">{children}</div>
    </div>
  );
}

export function useZoom() {
  const [held, setHeld] = useState<CardView | null>(null);
  const [hover, setHover] = useState<{ card: CardView; left: boolean } | null>(null);
  const state = useRef<Press | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  /** The click that ends a long press does nothing. */
  const swallow = useRef(false);
  const end = () => clearTimeout(timer.current);
  useEffect(() => end, []);

  const bind = (card: CardView | undefined) =>
    card && {
      onPointerDown: (e: PointerEvent) => {
        end();
        setHover(null);
        swallow.current = false;
        if (e.button !== 0) return;
        state.current = press(e.clientX, e.clientY, false);
        timer.current = setTimeout(() => {
          state.current = hold(state.current!);
          if (!state.current.held) return;
          swallow.current = true;
          setHeld(card);
        }, HOLD_MS);
      },
      onPointerMove: (e: PointerEvent) => {
        if (!state.current) return;
        state.current = move(state.current, e.clientX, e.clientY);
        if (state.current.moved) end();
      },
      onPointerUp: end,
      onPointerCancel: end,
      onPointerEnter: (e: PointerEvent) => {
        if (e.pointerType === "mouse") setHover({ card, left: e.clientX >= innerWidth / 2 });
      },
      onPointerLeave: () => {
        end();
        setHover(null);
      },
      onKeyDown: () => (swallow.current = false),
      onClickCapture: (e: MouseEvent) => {
        if (swallow.current) e.stopPropagation();
        else setHover(null);
        swallow.current = false;
      },
    };

  const preview = (card: CardView, most: number, part: number) => (
    <CardPreview card={card as unknown as Card} width={Math.min(most, innerWidth * part, innerHeight * 0.45)} />
  );
  const view = (held || hover) &&
    createPortal(
      <div className="zoom-layer">
        {held ? (
          <HeldPreview onClose={() => setHeld(null)}>
            {preview(held, 320, 0.7)}
            <button type="button">Close</button>
          </HeldPreview>
        ) : (
          <div className="hover-preview" style={hover!.left ? { left: 8 } : { right: 8 }}>
            {preview(hover!.card, 240, 0.3)}
          </div>
        )}
      </div>,
      document.body,
    );

  return { bind, view };
}
