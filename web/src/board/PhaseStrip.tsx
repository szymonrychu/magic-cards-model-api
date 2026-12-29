import { useRef } from "react";
import { PhaseIcon, STEPS } from "./phaseIcons";
import type { Rect } from "./layout";

const HOLD_MS = 350;
const SLOP = 10;

export interface Stops {
  mine: string[];
  theirs: string[];
}

export interface PhaseStripProps {
  area: Rect;
  columns: number;
  /** The engine's step; first strike damage lights the damage icon. */
  step: string;
  stops: Stops;
  onPhase?: (step: string) => void;
  /** A long press. */
  onHold?: (step: string) => void;
  /** A right click. */
  onMenu?: (step: string) => void;
}

export function stepName(step: string): string {
  const other = step.replaceAll("_", " ");
  return STEPS.find((s) => s.id === step)?.name ?? other.charAt(0).toUpperCase() + other.slice(1);
}

/** A step held still for long enough; the click that ends it does nothing. */
function useHold(onHold?: (step: string) => void) {
  const held = useRef(false);
  const pointer = useRef("");
  const drop = useRef(() => {});
  return {
    held,
    pointer,
    down(event: React.PointerEvent, id: string) {
      drop.current();
      held.current = false;
      pointer.current = event.pointerType;
      if (event.button !== 0 || !onHold) return;
      const { clientX: x, clientY: y } = event;
      const move = (e: PointerEvent) => Math.hypot(e.clientX - x, e.clientY - y) > SLOP && drop.current();
      const timer = setTimeout(() => {
        held.current = true;
        onHold(id);
      }, HOLD_MS);
      const end = () => drop.current();
      drop.current = () => {
        clearTimeout(timer);
        removeEventListener("pointermove", move);
        removeEventListener("pointerup", end);
        removeEventListener("pointercancel", end);
      };
      addEventListener("pointermove", move);
      addEventListener("pointerup", end);
      addEventListener("pointercancel", end);
    },
  };
}

export function PhaseStrip({ area, columns, step, stops, onPhase, onHold, onMenu }: PhaseStripProps) {
  const hold = useHold(onHold);
  const rows = Math.ceil(STEPS.length / columns);
  const icon = Math.floor(Math.min((area.w / columns) * 0.7, (area.h / rows) * 0.52, 34));
  return (
    <div
      className="phase-strip"
      data-testid="phase-strip"
      role="group"
      aria-label="Turn steps"
      style={{
        left: area.x,
        top: area.y,
        width: area.w,
        height: area.h,
        gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
        gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
      }}
    >
      {STEPS.map((s) => {
        const has = (list: string[]) => list.includes(s.id) || (s.id === "combat_damage" && list.includes("first_strike_damage"));
        const theirs = has(stops.theirs);
        const mine = has(stops.mine);
        const note = s.noStop
          ? "no stop, nobody gets priority here"
          : `stop: ${mine && theirs ? "both turns" : mine ? "my turn" : theirs ? "their turn" : "off"}${s.id === "combat_damage" && (mine || theirs) && ![...stops.mine, ...stops.theirs].includes(s.id) ? ", first strike only" : ""}`;
        return (
          <button
            key={s.id}
            type="button"
            className={`step${s.id === step ? " is-current" : ""}${s.noStop ? " no-stop" : ""}`}
            data-testid={`step-${s.id}`}
            aria-current={s.id === step ? "step" : undefined}
            aria-label={`${s.name}, ${note}`}
            title={`${s.name} (${note})`}
            onPointerDown={(e) => hold.down(e, s.id)}
            onKeyDown={() => (hold.held.current = false)}
            onClick={() => {
              if (!hold.held.current) onPhase?.(s.id);
              hold.held.current = false;
            }}
            onContextMenu={(e) => {
              e.preventDefault();
              // a finger's long press is the hold, not the menu
              if (hold.pointer.current !== "touch" && hold.pointer.current !== "pen") onMenu?.(s.id);
            }}
          >
            {theirs && <i className="stop stop-theirs" />}
            <span style={{ width: icon, height: icon }}>
              <PhaseIcon paths={s.paths} />
            </span>
            {mine && <i className="stop stop-mine" />}
          </button>
        );
      })}
    </div>
  );
}
