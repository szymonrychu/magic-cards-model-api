/** The whole card from a tile of a question or a viewer: a long press keeps it
 * up, a resting mouse shows it while it rests. It lies above every window. */
import { useEffect, useRef, useState, type MouseEvent, type PointerEvent } from "react";
import { createPortal } from "react-dom";
import type { Card } from "../api/types";
import type { CardView } from "../cards/types";
import { CardPreview } from "../play/CardPreview";
import { hold, HOLD_MS, move, press, type Press } from "../play/gesture";
import "../play/play.css";

export function useZoom() {
  const [held, setHeld] = useState<CardView | null>(null);
  const [hover, setHover] = useState<{ card: CardView; left: boolean } | null>(null);
  const state = useRef<Press | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  /** A press began on the open preview: the click of the long press that
   * opened it may land there too, and closes nothing. */
  const armed = useRef(false);
  const close = (e: MouseEvent) => {
    if (armed.current || !e.detail) setHeld(null);
  };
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
          armed.current = false;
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
      <div className="zoom-layer" onPointerDown={() => (armed.current = true)}>
        {held ? (
          <>
            <div className="backdrop" onClick={close} />
            <div className="big-preview">
              {preview(held, 320, 0.7)}
              <button type="button" onClick={close}>
                Close
              </button>
            </div>
          </>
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
