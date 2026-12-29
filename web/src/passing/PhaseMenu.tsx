import { useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { stepName } from "../board/PhaseStrip";
import type { ServerPassing } from "./server";

/** The menu at a step of the phase strip, as in Magic Online. */
export function PhaseMenu({ step, passing, close }: { step: string; passing: ServerPassing; close(): void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const own = ref.current!.getBoundingClientRect();
    const icon = document.querySelector(`[data-testid="step-${step}"]`)?.getBoundingClientRect();
    const x = icon ? icon.x + icon.width / 2 - own.width / 2 : (innerWidth - own.width) / 2;
    const above = icon ? icon.y - own.height - 6 : (innerHeight - own.height) / 2;
    const y = above >= 6 || !icon ? above : icon.bottom + 6;
    setAt({ left: Math.max(6, Math.min(x, innerWidth - own.width - 6)), top: Math.max(6, Math.min(y, innerHeight - own.height - 6)) });
  }, [step]);
  const side = passing.side(step);
  const mine = side === "mine" || side === "both";
  const theirs = side === "theirs" || side === "both";
  const set = (m: boolean, t: boolean) => void passing.setSide(step, m && t ? "both" : m ? "mine" : t ? "theirs" : "off");
  return (
    <>
      <div className="backdrop backdrop-clear" onClick={close} />
      <div className="card-menu" ref={ref} role="menu" aria-label={stepName(step)} data-testid="phase-menu" style={at ?? { visibility: "hidden", left: 0, top: 0 }}>
        <p className="card-menu-title">{stepName(step)}</p>
        <button
          type="button"
          role="menuitem"
          data-testid="pass-here"
          onClick={() => {
            flushSync(close);
            void passing.passUntilStep(step);
          }}
        >
          Pass until here, once
        </button>
        <button type="button" role="menuitemcheckbox" aria-checked={mine} data-testid="stop-mine" onClick={() => set(!mine, theirs)}>
          Stop in my turn: {mine ? "on" : "off"}
        </button>
        <button type="button" role="menuitemcheckbox" aria-checked={theirs} data-testid="stop-theirs" onClick={() => set(mine, !theirs)}>
          Stop in their turn: {theirs ? "on" : "off"}
        </button>
        <button type="button" className="quiet" onClick={close}>
          Close
        </button>
      </div>
    </>
  );
}
